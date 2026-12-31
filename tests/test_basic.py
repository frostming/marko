from __future__ import annotations

import html
import re
import sys
import textwrap

import pytest

import marko
from marko import block
from marko.ast_renderer import ASTRenderer, XMLRenderer
from marko.element import Element
from marko.md_renderer import MarkdownRenderer
from marko.source import Source
from tests.normalize import normalize_html
from tests.timing import assert_scales_linearly


class TestBasic:
    @pytest.mark.parametrize(
        "line", ["[l{i}]: /u{i}\n", "- [l{i}]: /u{i}\n", "> [l{i}]: /u{i}\n"]
    )
    def test_link_ref_def_run_scales_linearly(self, line):
        small = "".join(line.format(i=i) for i in range(1000))
        large = "".join(line.format(i=i) for i in range(4000))
        assert_scales_linearly(marko.convert, small, large)

    @pytest.mark.parametrize("opener", ["[a](", "![alt](", "[a]["])
    def test_unclosed_inline_link_openers_scale_linearly(self, opener):
        assert_scales_linearly(marko.convert, opener * 2000, opener * 8000)

    def test_nested_quotes_scale_linearly(self):
        assert_scales_linearly(marko.convert, "> " * 12 + "a", "> " * 24 + "a")

    @pytest.mark.parametrize("opener", ["[", "!["])
    @pytest.mark.parametrize("definition", ["", "\n\n[a]: /url\n"])
    def test_bracket_runs_scale_linearly(self, opener, definition):
        def make(n):
            return opener * n + "]" * n + definition

        assert_scales_linearly(marko.convert, make(2000), make(8000))

    @pytest.mark.parametrize(
        "template",
        [
            "{n:*a}{n:]}",  # closing brackets with no opener, after emphasis
            "{n:[}{n:*a}{n:]}",  # each closing bracket meets an opener behind emphasis
            "{n:[}{n:[a](b)}",  # each link deactivates the openers before it
        ],
    )
    def test_closing_brackets_after_delimiters_scale_linearly(self, template):
        def make(n):
            return re.sub(r"\{n:(.*?)\}", lambda m: m.group(1) * n, template)

        assert_scales_linearly(marko.convert, make(1500), make(6000))

    def test_reference_link_expansion_is_limited(self):
        # One long definition used many times would make output quadratic in
        # the input; past a limit on the expanded size, references stay text.
        url = "/" + "x" * 50000
        text = f"[a]: {url}\n\n" + "[a]" * 2000
        html = marko.convert(text)
        assert len(html) < 2_000_000  # it was 50 MB
        assert html.startswith(f'<p><a href="{url}">a</a>')
        assert html.endswith("[a][a]</p>\n")
        # Ordinary use of references is well within the limit.
        short = '[a]: /a-long-path/to/some/page.html "With a title"\n\n'
        assert marko.convert(short + "[a] " * 10000).count("<a href=") == 10000

    def test_link_destination_paren_nesting_limit(self):
        nested = "(" * 32 + ")" * 32
        assert f'href="{nested}"' in marko.convert(f"[a]({nested})")
        too_deep = "(" * 33 + ")" * 33
        assert "<a" not in marko.convert(f"[a]({too_deep})")

    def test_space_run_after_a_newline_scales_linearly(self):
        def make(n):
            return "a\nb" + " " * n + "c"

        assert_scales_linearly(marko.convert, make(4000), make(16000))

    def test_line_breaks_after_spaces_and_backslashes(self):
        text = "a \nb  \nc\\  \nd \\\ne\\\\\nf\ng   \\\nh"
        assert marko.convert(text) == (
            "<p>a\nb<br />\nc\\<br />\nd <br />\ne\\\nf\ng   <br />\nh</p>\n"
        )

    def test_lazy_lines_in_deep_quotes_scale_linearly_with_depth(self):
        # Each lazy line used to try every depth from the top, matching a prefix
        # as long as the depth at each one.
        lazy_lines = "a\n" + "b\n" * 2000
        assert_scales_linearly(
            marko.parse, ">" * 40 + lazy_lines, ">" * 240 + lazy_lines, limit=10
        )

    @pytest.mark.parametrize("tail", ["x", "#", "\\#"])
    def test_atx_heading_with_long_space_run_scales_linearly(self, tail):
        assert_scales_linearly(
            marko.parse, "#" + " " * 8000 + tail, "#" + " " * 32000 + tail
        )

    @pytest.mark.parametrize(
        "text, html",
        [
            ("# a  b  #  ", "<h1>a  b</h1>\n"),
            ("#  #", "<h1></h1>\n"),
            ("# a#  ", "<h1>a#</h1>\n"),
            ("# a \\#  ", "<h1>a #</h1>\n"),
            ("#\t\ta # # \t", "<h1>a #</h1>\n"),
        ],
    )
    def test_atx_heading_closing_sequence(self, text, html):
        assert marko.convert(text) == html

    def test_quote_marker_takes_the_following_space(self):
        # The space after ">" belongs to the marker, so "  > b" is not indented
        # enough to continue the list item and starts a quote after the list.
        assert marko.convert("> - a\n>\n>  > b\n") == (
            "<blockquote>\n<ul>\n<li>a</li>\n</ul>\n"
            "<blockquote>\n<p>b</p>\n</blockquote>\n</blockquote>\n"
        )

    @pytest.mark.parametrize(
        "text, html",
        [
            ("> \t- a", "<ul>\n<li>a</li>\n</ul>"),
            ("> \t1. a", "<ol>\n<li>a</li>\n</ol>"),
            ("> \t# a", "<h1>a</h1>"),
            ("> \t---", "<hr />"),
            ("> \t> a", "<blockquote>\n<p>a</p>\n</blockquote>"),
            ("> \t```\n> x\n> ```", "<pre><code>x\n</code></pre>"),
            ("> \t    a", "<pre><code>  a\n</code></pre>"),
        ],
    )
    def test_tab_after_quote_marker_and_space(self, text, html):
        # The tab starts at column 2, so it is worth only two columns of indentation.
        expected = f"<blockquote>\n{html}\n</blockquote>"
        assert marko.convert(text).strip() == expected

    def test_nested_containers_with_lazy_continuation(self):
        text = "> - a\n>   - b\nlazy\n> - c\n>\n>   para\n"
        assert marko.convert(text) == (
            "<blockquote>\n<ul>\n<li>\n<p>a</p>\n<ul>\n<li>b\nlazy</li>\n</ul>\n"
            "</li>\n<li>\n<p>c</p>\n<p>para</p>\n</li>\n</ul>\n</blockquote>\n"
        )

    @pytest.mark.parametrize(
        "text, html",
        [
            # The tab after ">" leaves 2 columns, so "  >" is indented 4 columns.
            (">\t  >", "<blockquote>\n<pre><code>&gt;\n</code></pre>\n</blockquote>\n"),
            (">\t >", "<blockquote>\n<blockquote>\n</blockquote>\n</blockquote>\n"),
            (
                "- >\t  >",
                "<ul>\n<li>\n<blockquote>\n<blockquote>\n</blockquote>\n"
                "</blockquote>\n</li>\n</ul>\n",
            ),
        ],
    )
    def test_quote_marker_after_partly_consumed_tab(self, text, html):
        # It used to open a quote that could not match its own first line, and the
        # parse looped forever.
        assert marko.convert(text) == html

    def test_link_ref_defs_in_list_items_still_resolve(self):
        text = "".join(f"- [l{i}]: /u{i}\n" for i in range(50)) + "\n[l0] [l49]\n"
        html = marko.convert(text)
        assert '<a href="/u0">l0</a>' in html
        assert '<a href="/u49">l49</a>' in html

    @pytest.mark.parametrize(
        "text, expected",
        [
            ("- [x]: /u\n- a\n", "<ul>\n<li>\n</li>\n<li>a</li>\n</ul>\n"),
            ("1. [x]: /u\n2. a\n", "<ol>\n<li>\n</li>\n<li>a</li>\n</ol>\n"),
            (
                '- [x]: /u\n  "t"\n- [y]: /v\n- a\n',
                "<ul>\n<li>\n</li>\n<li>\n</li>\n<li>a</li>\n</ul>\n",
            ),
            (
                "> - [x]: /u\n> - a\n",
                "<blockquote>\n<ul>\n<li>\n</li>\n<li>a</li>\n</ul>\n</blockquote>\n",
            ),
            ("- [x]: /u\n  a\n", "<ul>\n<li>\na</li>\n</ul>\n"),
        ],
    )
    def test_link_ref_def_first_in_list_item(self, text, expected):
        # The definition takes the first line of the item, so the next line is
        # not the line of the item, and its marker starts the next item.
        assert marko.convert(text) == expected

    def test_cr_line_terminator_no_infinite_loop(self):
        assert marko.convert("-\r-") == marko.convert("-\n-")

    @pytest.mark.parametrize(
        "text",
        ["-\f-", "a\f# b", "a\f- b", "a\f> b", "1.\fx", "a\f```\nb"],
    )
    def test_form_feed_is_not_a_line_ending(self, text):
        # A form feed is whitespace inside a line, not a line ending, so it must
        # not start a new block. It used to send list parsing into a loop.
        assert marko.convert(text) == f"<p>{html.escape(text, quote=False)}</p>\n"

    @pytest.mark.parametrize("whitespace", ["\u00a0", "\u3000"])
    def test_unicode_whitespace_only_line_does_not_split_paragraph(self, whitespace):
        text = f"a\n{whitespace}\nb"
        assert marko.convert(text) == f"<p>a\n{whitespace}\nb</p>\n"

    @pytest.mark.parametrize("whitespace", ["\u00a0", "\u3000", "\u2003", "\v", "\f"])
    def test_paragraph_is_stripped_of_spaces_and_tabs_only(self, whitespace):
        # U+3000 indents the first line of a paragraph in Chinese and Japanese text
        line = f"{whitespace}foo{whitespace}"
        assert marko.convert(f"  {line} \t") == f"<p>{line}</p>\n"
        assert marko.convert(f"{line}\n{line}") == f"<p>{line}\n{line}</p>\n"
        assert marko.convert(f"- {line}") == f"<ul>\n<li>{line}</li>\n</ul>\n"
        assert marko.convert(whitespace) == f"<p>{whitespace}</p>\n"

    @pytest.mark.parametrize("whitespace", ["\u00a0", "\u3000", "\u2003", "\v", "\f"])
    def test_setext_heading_is_stripped_of_spaces_and_tabs_only(self, whitespace):
        line = f"{whitespace}foo{whitespace}"
        assert marko.convert(f"  {line} \t\n===") == f"<h1>{line}</h1>\n"
        assert marko.convert(f"{line}\n{line}\n---") == f"<h2>{line}\n{line}</h2>\n"

    @pytest.mark.parametrize("whitespace", [" ", "　", " ", "\v", "\f"])
    @pytest.mark.parametrize("marker", ["***", "---", "___"])
    def test_thematic_break_ends_with_a_space_or_a_tab_only(self, marker, whitespace):
        text = f"{marker}{whitespace}"
        assert marko.convert(text) == f"<p>{html.escape(text, quote=False)}</p>\n"
        assert marko.convert(f"{marker} \t") == "<hr />\n"

    @pytest.mark.parametrize("whitespace", ["\u00a0", "\u3000", "\u2003", "\v", "\f"])
    def test_heading_marker_needs_a_space_or_a_tab(self, whitespace):
        # Only a space or a tab ends the "#": any other whitespace is text, so
        # this is a paragraph, as for the "#\xa01.3.2" in a CHANGELOG
        text = f"#{whitespace}foo"
        assert marko.convert(text) == f"<p>{text}</p>\n"

    @pytest.mark.parametrize("whitespace", ["\u00a0", "\u3000"])
    def test_heading_is_stripped_of_spaces_and_tabs_only(self, whitespace):
        assert marko.convert(f"# {whitespace}foo{whitespace}") == (
            f"<h1>{whitespace}foo{whitespace}</h1>\n"
        )
        # The closing sequence follows a space or a tab
        assert marko.convert(f"# foo{whitespace}#") == f"<h1>foo{whitespace}#</h1>\n"
        assert marko.convert("# foo\t#\t") == "<h1>foo</h1>\n"

    @pytest.mark.parametrize("whitespace", [" ", "　", " ", "\v", "\f"])
    @pytest.mark.parametrize("underline", ["===", "-"])
    def test_setext_underline_ends_with_a_space_or_a_tab_only(
        self, underline, whitespace
    ):
        text = f"a\n{underline}{whitespace}"
        assert marko.convert(text) == f"<p>a\n{underline}{whitespace}</p>\n"
        assert marko.convert(f"a\n{underline} \t").startswith("<h")

    @pytest.mark.parametrize(
        "text, paragraph",
        [
            ('[foo]: /url\n"title\n\n[foo]', "<p>&quot;title</p>"),
            ("[foo]: /url\n'title\n\n[foo]", "<p>'title</p>"),
            ("[foo]: /url\n(title\n\n[foo]", "<p>(title</p>"),
            ('[foo]: /url\n"title\n\nmore"\n\n[foo]', "<p>&quot;title</p>"),
        ],
    )
    def test_link_ref_def_with_invalid_title_on_next_line(self, text, paragraph):
        res = marko.convert(text)
        assert res.startswith(paragraph + "\n")
        assert '<p><a href="/url">foo</a></p>' in res

    @pytest.mark.parametrize(
        "line, block",
        [
            ("***", "<hr />"),
            ("___", "<hr />"),
            ("```", "<pre><code></code></pre>"),
            ("~~~", "<pre><code></code></pre>"),
            ("<div>", "<div>"),
            ("<!-- c -->", "<!-- c -->"),
            ("<script>", "<script>"),
            ("</p>", "</p>"),
        ],
    )
    @pytest.mark.parametrize("prefix", ["", "- "])
    def test_link_ref_def_destination_line_breaks_paragraph(self, prefix, line, block):
        # A line that starts a block ends the paragraph that the definition is in,
        # so it cannot be the destination, and the label stays in the paragraph.
        indent = " " * len(prefix)
        res = marko.convert(f"{prefix}[foo]:\n{indent}{line}\n")
        assert "[foo]:" in res
        assert block in res

    @pytest.mark.parametrize(
        "text",
        [
            "[foo]:\n/url\n\n[foo]",
            "[foo]:\n<url>\n\n[foo]",
            "- [foo]:\n  /url\n\n[foo]",
        ],
    )
    def test_link_ref_def_destination_on_next_line(self, text):
        assert "<a href=" in marko.convert(text)

    @pytest.mark.parametrize(
        "text, html",
        [
            ("[foo]:\n---", "<h2>[foo]:</h2>"),
            ("[foo]:\n--", "<h2>[foo]:</h2>"),
            ("[foo]:\n===", "<h1>[foo]:</h1>"),
            ("[foo]:\n- ", "<h2>[foo]:</h2>"),
            ("[foo]:\n---\n\n[foo]", "<h2>[foo]:</h2>\n<p>[foo]</p>"),
            ("[foo]:\n/url\n---", "<hr />"),
        ],
    )
    def test_setext_underline_is_not_a_link_reference_destination(self, text, html):
        assert marko.convert(text).strip() == html

    def test_cdata_html_block_ends_at_cdata_end(self):
        res = marko.convert("<![CDATA[\na > b\nc\n]]>\nfoo\n")
        assert res == "<![CDATA[\na > b\nc\n]]>\n<p>foo</p>\n"

    @pytest.mark.parametrize("text", ["<! x\n", "<!1\n", "<![x\n"])
    def test_declaration_html_block_needs_a_letter(self, text):
        assert marko.convert(text).startswith("<p>&lt;!")

    @pytest.mark.parametrize("whitespace", [" ", "　", " ", "\v", "\f"])
    @pytest.mark.parametrize("fence", ["```", "~~~"])
    def test_closing_fence_ends_with_a_space_or_a_tab_only(self, fence, whitespace):
        closing = f"{fence}{whitespace}"
        assert marko.convert(f"{fence}\nx\n{closing}\ny\n{fence}\n") == (
            f"<pre><code>x\n{closing}\ny\n</code></pre>\n"
        )
        assert marko.convert(f"{fence}\nx\n{fence} \t\n") == (
            "<pre><code>x\n</code></pre>\n"
        )

    @pytest.mark.parametrize(
        "text, html",
        [
            ("[foo]: /url(\n\n[foo]", "<p>[foo]: /url(</p>\n<p>[foo]</p>\n"),
            ("[foo]: /url(bar\n\n[foo]", "<p>[foo]: /url(bar</p>\n<p>[foo]</p>\n"),
            ('[foo](/url( "title")', "<p>[foo](/url( &quot;title&quot;)</p>\n"),
        ],
    )
    def test_link_dest_with_unbalanced_parenthesis(self, text, html):
        assert marko.convert(text) == html

    @pytest.mark.parametrize(
        "text, html",
        [
            ("[a](/u\\\n)", '<a href="/u%5C">a</a>'),
            ('[a](/u\\\n"t")', '<a href="/u%5C" title="t">a</a>'),
            ('[a](/u\\ "t")', '<a href="/u%5C" title="t">a</a>'),
            ("[a](/u\\\\)", '<a href="/u%5C">a</a>'),
            ("[a](/u\\))", '<a href="/u)">a</a>'),
            ("[r]: /u\\\n\n[r]", '<a href="/u%5C">r</a>'),
            ('[r]: /u\\\n"t"\n\n[r]', '<a href="/u%5C" title="t">r</a>'),
        ],
    )
    def test_backslash_before_whitespace_in_link_destination(self, text, html):
        # A backslash is not an escape before whitespace, so it ends the destination.
        assert marko.convert(text).strip() == f"<p>{html}</p>"

    @pytest.mark.parametrize(
        "text, html",
        [
            ("```\nfoo", "<pre><code>foo\n</code></pre>\n"),
            (
                "~~~ py\nfoo\nbar",
                '<pre><code class="language-py">foo\nbar\n</code></pre>\n',
            ),
            (
                "> ```\n> foo",
                "<blockquote>\n<pre><code>foo\n</code></pre>\n</blockquote>\n",
            ),
            ("<div>\nfoo", "<div>\nfoo\n"),
            ("- <div>foo", "<ul>\n<li>\n<div>foo\n</li>\n</ul>\n"),
        ],
    )
    def test_block_at_end_of_input_without_newline(self, text, html):
        assert marko.convert(text) == html
        assert marko.convert(text + "\n") == html

    @pytest.mark.parametrize(
        "text, html",
        [
            (
                '[x](/u\\&amp; "t\\&ouml;")',
                '<p><a href="/u&amp;amp%3B" title="t&amp;ouml;">x</a></p>\n',
            ),
            ("[x](</u\\&#35;>)", '<p><a href="/u&amp;#35%3B">x</a></p>\n'),
            (
                '![x](/i\\&amp; "t\\&amp;")',
                '<p><img src="/i&amp;amp%3B" alt="x" title="t&amp;amp;" /></p>\n',
            ),
            (
                '[x]\n\n[x]: /u\\&amp; "t\\&amp;"',
                '<p><a href="/u&amp;amp%3B" title="t&amp;amp;">x</a></p>\n',
            ),
            (
                "``` a\\&ouml;b\n```",
                '<pre><code class="language-a&amp;ouml;b"></code></pre>\n',
            ),
            (
                "``` a\\\\&ouml;\n```",
                '<pre><code class="language-a\\ö"></code></pre>\n',
            ),
        ],
    )
    def test_escaped_ampersand_is_not_an_entity(self, text, html):
        assert marko.convert(text) == html

    @pytest.mark.parametrize(
        "text, html",
        [
            ("\\`` `", "<p>`<code> </code></p>\n"),
            ("\\``)`", "<p>`<code>)</code></p>\n"),
            (
                "`A` (`B ? \\`${C}\\``) and `D`",
                "<p><code>A</code> (<code>B ? \\</code>${C}`<code>) and </code>D`</p>\n",
            ),
            ("x \\`` `y` z", "<p>x `<code> </code>y` z</p>\n"),
            (
                "\\``a` [b](/u) `c`",
                '<p>`<code>a</code> <a href="/u">b</a> <code>c</code></p>\n',
            ),
            # the backslash is escaped, so the backticks after it are a run
            ("\\\\``x`", "<p>\\``x`</p>\n"),
            # inside a code span the backslash is a plain character
            ("`a\\`b`", "<p><code>a\\</code>b`</p>\n"),
        ],
    )
    def test_escaped_backtick_does_not_open_a_code_span(self, text, html):
        # The backtick that a backslash escapes is text, so the one after it
        # opens a code span, in the paragraph and when links are searched for
        assert marko.convert(text) == html

    @pytest.mark.parametrize(
        "text, html",
        [
            ("*a***a*\n", "<p><em>a</em>*<em>a</em></p>\n"),
            ("*foo***bar*\n", "<p><em>foo</em>*<em>bar</em></p>\n"),
        ],
    )
    def test_rule_of_three_uses_the_whole_delimiter_run(self, text, html):
        # After `***` closes the first `*`, the `**` left of it still belongs
        # to a run of 3, so it can close with the last `*` (3 + 1 = 4)
        assert marko.convert(text) == html

    def test_long_paragraph_with_many_links_and_emphasis(self):
        text = " ".join(f"*e{i}* [l{i}](/u{i}) `c` \\* x" for i in range(200))
        html = marko.convert(text)
        assert html.count("<a href=") == 200
        assert html.count("<em>") == 200
        assert html.count("<code>c</code>") == 200
        assert html.count(" * x") == 200
        assert '<a href="/u199">l199</a>' in html

    @pytest.mark.parametrize(
        "html", ["<!doctype html>", "<!X>", "<!ELEMENT br EMPTY>", "<!x\ny>"]
    )
    def test_inline_declaration(self, html):
        assert marko.convert(f"a {html} b") == f"<p>a {html} b</p>\n"

    def test_error_in_image_alt_text_does_not_break_renderer(self):
        markdown = marko.Markdown()
        doc = markdown.parse("![alt](/a.png)\n")

        def fail(element):
            raise ValueError("render failed")

        markdown.renderer.render_plain_text = fail  # type: ignore[method-assign]
        with pytest.raises(ValueError):
            markdown.render(doc)
        assert markdown.convert("*hi*\n") == "<p><em>hi</em></p>\n"

    @pytest.mark.parametrize(
        "text", ["[a](\ud800)", "![a](/x\udc00y)", "<http://x/\ud800>"]
    )
    def test_lone_surrogate_in_link_destination(self, text):
        assert "%EF%BF%BD" in marko.convert(text)

    def test_repr_without_objprint_visits_each_element_once(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "objprint", None)
        doc = marko.parse("> " * 16 + "a\n")
        calls = 0
        original_repr = Element.__repr__

        def counting_repr(self):
            nonlocal calls
            calls += 1
            return original_repr(self)

        monkeypatch.setattr(Element, "__repr__", counting_repr)
        result = repr(doc)
        # Document, 16 quotes, a paragraph and its raw text
        assert calls == 19
        assert result.count("<Quote children=[") == 16
        assert "<RawText children='a'>" in result

    def test_xml_renderer(self):
        text = "[Overview](#overview)\n\n* * *"
        markdown = marko.Markdown(renderer=XMLRenderer)
        res = markdown(text)
        assert '<?xml version="1.0" encoding="UTF-8"?>' in res
        assert 'dest="#overview"' in res

    def test_ast_renderer(self):
        text = "[Overview](#overview)\n\n* * *"
        markdown = marko.Markdown(renderer=ASTRenderer)
        res = markdown(text)
        assert isinstance(res, dict)
        assert res["element"] == "document"
        assert res["children"][0]["element"] == "paragraph"

    def test_ast_renderer_unescape_raw_text(self):
        markdown = marko.Markdown(renderer=ASTRenderer)
        res = markdown("&lt;&#42;")
        assert res["children"][0]["children"][0]["children"] == "<*"

        res = markdown("    &lt;&#42;")
        assert res["children"][0]["children"][0]["children"] == "&lt;&#42;\n"

    def test_markdown_renderer(self):
        with open("tests/samples/syntax.md", encoding="utf-8") as f:
            text = f.read()

        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert normalize_html(marko.convert(rerendered)) == normalize_html(
            marko.convert(text)
        )

    def test_markdown_renderer_loose_list(self):
        # A loose list (items separated by blank lines) must round-trip unchanged.
        # Before the fix, render_list() emitted tight spacing regardless of
        # element.tight, converting the loose list to a tight list and producing
        # different HTML output.
        for text in (
            "- item1\n\n- item2\n",
            "- a\n\n- b\n\n- c\n",
            "1. first\n\n2. second\n",
        ):
            markdown = marko.Markdown(renderer=MarkdownRenderer)
            rerendered = markdown(text)
            assert (
                rerendered == text
            ), f"loose list not preserved: {text!r} -> {rerendered!r}"
            assert normalize_html(marko.convert(rerendered)) == normalize_html(
                marko.convert(text)
            )

    @pytest.mark.parametrize(
        "text",
        [
            "> foo\n>\n> bar\n",
            "> # Title\n>\n> text\n",
            "> - a\n>\n> - b\n",
            "> > foo\n> >\n> > bar\n",
            "- a\n\n  > q1\n  >\n  > q2\n",
        ],
    )
    def test_markdown_renderer_quote_with_blank_lines(self, text):
        # A blank line inside a block quote keeps its ">", so the quote isn't split.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == text
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text",
        [
            "> <details>\n> <summary>More</summary>\n> Hidden text\n> </details>\n",
            "> <!--\n> a comment\n>\n> more\n> -->\n",
            "- <div>\n  <p>inside</p>\n  </div>\n",
            "1. <table>\n   <tr><td>x</td></tr>\n   </table>\n",
            "<div>\nplain\n</div>\n",
        ],
    )
    def test_markdown_renderer_html_block_in_container(self, text):
        # Every line of an HTML block keeps the quote markers or list indentation.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == text
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text",
        [
            "Foo\nBar\n---\n",
            "Foo *bar\nbaz*\n===\n",
            "> Foo\n> Bar\n> ===\n",
            "- Foo\n  Bar\n  ---\n",
        ],
    )
    def test_markdown_renderer_multiline_setext_heading(self, text):
        # A heading on several lines stays a setext heading; an ATX one would
        # keep only the first line.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == text
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text",
        [
            "1) one\n2) two\n",
            "1. foo\n2. bar\n3) baz\n",
            "3) start at three\n",
            "> 1) quoted\n",
        ],
    )
    def test_markdown_renderer_ordered_list_delimiter(self, text):
        # "1." and "1)" are different list markers; a change of marker starts a new list.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == text
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text",
        [
            "- foo\n-\n- bar\n",
            "1. foo\n2.\n3. bar\n",
            "*\n",
            "> - a\n> -\n",
            "- a\n\n-\n\n- b\n",
            "- >\n- a\n",
            "1. >\n",
            "- - >\n",
            "> - >\n",
            "- >\n\n  b\n",
        ],
    )
    def test_markdown_renderer_empty_list_item(self, text):
        # An empty list item, or one that starts with an empty quote, keeps its
        # marker.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == text
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text",
        [
            "   - foo\n\n    code\n",
            "  2. foo\n\n\tcode\n",
            "  1. foo\n  2. bar\n\n    code\n",
            "- foo\n\n     - bar\n\n      code\n",
            ">   1) foo\n>\n>     code\n",
            "- foo\n*\n\n    code\n",
            "  - foo\n  1. bar\n\n    code\n",
        ],
    )
    def test_markdown_renderer_list_before_indented_code(self, text):
        # The code block stays after the list instead of joining its last item,
        # and the lists next to it are not nested in each other.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert marko.convert(rerendered) == marko.convert(text)
        assert "<pre><code>" in marko.convert(rerendered)

    @pytest.mark.parametrize(
        "text",
        [
            "- foo\n    - bar\n    <!-- baz -->\n",
            "- foo\n    - bar\n\n    <!-- baz -->\n",
            "- foo\n    - bar\n    <div>baz</div>\n",
            "- foo\n    - bar\n        - baz\n        <!-- qux -->\n",
            "-    foo\n\n  <!-- bar -->\n",
            "> - foo\n>     - bar\n>     <!-- baz -->\n",
            "-   foo\n\n  <div>\n  bar\n  </div>\n",
        ],
    )
    def test_markdown_renderer_list_before_indented_html(self, text):
        # The spaces before the HTML are part of the block: it stays after the
        # list instead of joining its last item.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text",
        [
            "Contact <foo@bar.example.com>.\n",
            "<foo+special@Bar.baz-bar0.com>\n",
            "<mailto:foo@bar.example.com>\n",
            "<https://example.com/a_b>\n",
        ],
    )
    def test_markdown_renderer_auto_link(self, text):
        # An email address is not written with the "mailto:" of its destination.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == text
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text, expected",
        [
            ("**_foo_**\n", "**_foo_**\n"),
            ("__*foo*__\n", "**_foo_**\n"),
            ("*_foo_*\n", "*_foo_*\n"),
            ("**_*foo*_**\n", "**_*foo*_**\n"),
            ("- **_Note:_** bar\n", "- **_Note:_** bar\n"),
            ("***foo***\n", "***foo***\n"),
            ("foo***bar***baz\n", "foo***bar***baz\n"),
        ],
    )
    def test_markdown_renderer_nested_emphasis(self, text, expected):
        # Emphasis directly in emphasis keeps its delimiters apart from the outer ones.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == expected
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text, expected",
        [
            ("foo _*_\n", "foo *\\**\n"),
            ("foo __*__\n", "foo **\\***\n"),
            ("__*nix__ (Linux)\n", "**\\*nix** (Linux)\n"),
            ("_*foo_\n", "*\\*foo*\n"),
            ("_foo*_\n", "*foo\\**\n"),
            ("_a*b_\n", "*a\\*b*\n"),
            ("*foo __bar *baz bim__ bam*\n", "*foo **bar \\*baz bim** bam*\n"),
            # a `*` that is already escaped stays as it is
            ("*\\*foo*\n", "*\\*foo*\n"),
            # a `*` outside emphasis is left alone
            ("foo * bar\n", "foo * bar\n"),
        ],
    )
    def test_markdown_renderer_asterisk_in_emphasis(self, text, expected):
        # The emphasis is written with `*`, so a `*` in its text is escaped, or it
        # would join the delimiter.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == expected
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text, expected",
        [
            ("Foo\n    ***\n", "Foo\n\\*\\*\\*\n"),
            ("foo\n    # bar\n", "foo\n\\# bar\n"),
            ("Foo\n    ---\n", "Foo\n\\---\n"),
            ("Foo\n    =\n", "Foo\n\\=\n"),
            ("foo\n    - bar\n", "foo\n\\- bar\n"),
            ("foo\n    1. bar\n", "foo\n1\\. bar\n"),
            ("foo\n    > bar\n", "foo\n\\> bar\n"),
            ("foo\n    ```\n", "foo\n\\```\n"),
            # the line break after an escaped backslash is a soft line break
            ("foo\\\\\n    - bar\n", "foo\\\\\n\\- bar\n"),
            ("foo\\\\\n    # bar\n", "foo\\\\\n\\# bar\n"),
            ("foo\\\\\n    > bar\n    1. baz\n", "foo\\\\\n\\> bar\n1\\. baz\n"),
            # the rest of a run of delimiters must not close an emphasis before it
            ("*a\n    **\n", "*a\n\\*\\*\n"),
            ("*a\n    ** b\n", "*a\n\\*\\* b\n"),
            ("_a\n    __\n", "_a\n\\_\\_\n"),
            ("**a\n    **\n", "**a\n\\*\\*\n"),
            ("foo\n    **bar**\n", "foo\n**bar**\n"),
            # the same inside an emphasis, a link and an image
            ("*a\n    - m\na*\n", "*a\n\\- m\na*\n"),
            ("**a\n    # m\nb**\n", "**a\n\\# m\nb**\n"),
            ("_a\n    > m\nb_\n", "*a\n\\> m\nb*\n"),
            ("[a\n    1. m\nb](u)\n", "[a\n1\\. m\nb](u)\n"),
            ("![a\n    ```\nb](u)\n", "![a\n\\```\nb](u)\n"),
            ("*[a\n    - m\nb](u)*\n", "*[a\n\\- m\nb](u)*\n"),
            # and in the title of a link or an image
            ("[a](u 'x\n    - y')\n", '[a](u "x\n\\- y")\n'),
            ("![a](u 'x\n    # y')\n", '![a](u "x\n\\# y")\n'),
            ("[a](u 'x\n    1. y\n    > z')\n", '[a](u "x\n1\\. y\n\\> z")\n'),
            ("[a](u 'x\n    y')\n", '[a](u "x\ny")\n'),
            ("> foo\n    - bar\n", "> foo\n\\- bar\n"),
            ("- a\n - b\n  - c\n   - d\n    - e\n", "- a\n- b\n- c\n- d\n\\- e\n"),
            # lines that cannot start a block are left alone
            ("foo\n    2. bar\n    -bar\n    #5\n", "foo\n2. bar\n-bar\n#5\n"),
        ],
    )
    def test_markdown_renderer_paragraph_continuation_block_start(self, text, expected):
        # A continuation line loses its indentation, so a leading block marker
        # is escaped to keep it in the paragraph.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == expected
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text, expected",
        [
            ("- foo\n  2. bar\n", "- foo\n2\\. bar\n"),
            ("- foo\n  2026. bar\n", "- foo\n2026\\. bar\n"),
            ("1. foo\n   10) bar\n", "1. foo\n10\\) bar\n"),
            ("> foo\n> 2. bar\n", "> foo\n2\\. bar\n"),
            ("- a\n  - foo\n    3. bar\n", "- a\n  - foo\n3\\. bar\n"),
            # a number that does not start a list item is left alone
            ("- foo\n  2.bar\n  2 . baz\n", "- foo\n2.bar\n2 . baz\n"),
            # outside a container the line is a continuation without an escape
            ("foo\n2026. bar\n", "foo\n2026. bar\n"),
        ],
    )
    def test_markdown_renderer_numbered_continuation_line_in_container(
        self, text, expected
    ):
        # A numbered line that is not indented ends a list item or a quote, so
        # its marker is escaped to keep the line in the paragraph.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == expected
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text, expected",
        [
            ("foo\n    <!-- x -->\nbar\n", "foo\n    <!-- x -->\nbar\n"),
            ("foo\n    <div>x</div>\n", "foo\n    <div>x</div>\n"),
            ("foo\n    <pre>x</pre> y\n", "foo\n    <pre>x</pre> y\n"),
            ("foo\n    <?php x ?> y\n", "foo\n    <?php x ?> y\n"),
            ("> foo\n>     <div>x</div>\n", "> foo\n>     <div>x</div>\n"),
            (
                "- a\n  - foo\n      <div>x</div>\n",
                "- a\n  - foo\n      <div>x</div>\n",
            ),
            # text that is not a tag cannot be indented, so it is escaped
            ("foo\n    <div\n", "foo\n\\<div\n"),
            # a tag that cannot interrupt a paragraph is left alone
            ("foo\n<span>x</span>\n", "foo\n<span>x</span>\n"),
        ],
    )
    def test_markdown_renderer_html_start_on_continuation_line(self, text, expected):
        # A line that starts with a tag of an HTML block ends the paragraph, so
        # a continuation line like that is indented (or escaped) to stay in it.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == expected
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text, expected",
        [
            ("foo\n    - m\n===\n", "foo\n\\- m\n===\n"),
            ("foo\n    # h\nbar\n---\n", "foo\n\\# h\nbar\n---\n"),
            ("foo\n    > q\n===\n", "foo\n\\> q\n===\n"),
            ("foo\n    1. x\n===\n", "foo\n1\\. x\n===\n"),
            ("foo\n    ```\n---\n", "foo\n\\```\n---\n"),
            ("foo\n    <div>\n===\n", "foo\n    <div>\n===\n"),
            ("- foo\n  2. x\n  ===\n", "- foo\n  2\\. x\n  ===\n"),
            # a line that starts no block is left alone
            ("foo\nbar\n===\n", "foo\nbar\n===\n"),
        ],
    )
    def test_markdown_renderer_setext_heading_continuation_line(self, text, expected):
        # A continuation line of a multi-line setext heading loses its indentation
        # like one of a paragraph, so a block marker at its start is escaped.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == expected
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text, expected",
        [
            # a backslash that is not an escape, before a soft line break
            ("foo\\ \nbar\n", "foo\\\\\nbar\n"),
            ("C:\\dir\\ \nnext\n", "C:\\dir\\\\\nnext\n"),
            # the same before a hard line break
            ("foo\\  \nbar\n", "foo\\\\\\\nbar\n"),
            ("- foo\\ \n  bar\n", "- foo\\\\\nbar\n"),
            # an escaped backslash and a hard line break are left alone
            ("foo\\\\\nbar\n", "foo\\\\\nbar\n"),
            ("foo\\\nbar\n", "foo\\\nbar\n"),
            # a backslash at the end of the paragraph is not before a line break
            ("foo\\ \n", "foo\\\n"),
        ],
    )
    def test_markdown_renderer_backslash_before_line_break(self, text, expected):
        # The backslash of the text must not pair with a line break: "foo\\"
        # followed by a newline is a hard line break, not a backslash.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == expected
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text, expected",
        [
            ("Foo **  \nbar*\n", "Foo **  \nbar*\n"),
            ("a _  \nb_ c\n", "a _  \nb_ c\n"),
            ("- a **  \n  b*\n", "- a **  \nb*\n"),
            # a delimiter that is not the end of the text, or a hard line break that is
            # a backslash, is left as it was
            ("*a*  \nb\n", "*a*\\\nb\n"),
            ("a\\*  \nb\n", "a\\*\\\nb\n"),
            ("foo  \nbar\n", "foo\\\nbar\n"),
        ],
    )
    def test_markdown_renderer_hard_line_break_after_delimiter(self, text, expected):
        # A backslash next to a "*" or "_" that is text makes it open an emphasis,
        # which the spaces of the hard line break did not.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == expected
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text",
        [
            "- foo [x]\n\n  [x]: /url\n",
            '- foo [x]\n\n  [x]: /url "Title"\n\n- bar\n',
            "> [foo]: /url\n\n[foo]\n",
            "> foo\n>\n> [r]: /url\n> bar [r]\n",
        ],
    )
    def test_markdown_renderer_link_ref_def_in_container(self, text):
        # A link reference definition in a list item or a quote stays in it.
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == text
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text",
        [
            "```\n```\n",
            "```\n\n```\n",
            "```\ncode\n\n```\n",
            "```python\ncode\n```\n",
            "````python\nbefore\n```\nafter\n````\n",
            "~~~\nbefore\n```\nafter\n~~~\n",
            "~~~\n``````\n```\n~~~\n",
            "~~~\n  ```\t\n~~~\n",
            "~~~c`lang\ncode\n~~~\n",
            "~~~python extra`info\ncode\n~~~\n",
            "~~~ ~`lang\ncode\n~~~\n",
            "> ~~~\n> ```\n> ~~~\n",
            "- ~~~\n  ```\n  ~~~\n",
        ],
    )
    def test_markdown_renderer_code_fence_roundtrip(self, text):
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize(
        "text",
        [
            '```python\nprint("opensearch\u4ea7\u54c1\u6587\u6863")\n```\n',
            "    \u4e2d\u56fd2018\u5e74\n",
            "> ```\n> \u751f\u6210\u3055\u308c\u308bPDF\n> ```\n",
        ],
    )
    def test_markdown_renderer_keeps_cjk_in_code_blocks(self, text):
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        assert markdown(text) == text
        # paragraphs still get a space between CJK characters and latin letters
        assert markdown("\u4e2d\u56fd2018\u5e74\n") == "\u4e2d\u56fd 2018 \u5e74\n"

    @pytest.mark.parametrize(
        "text",
        [
            "* - ``--optimize 3``\n  - ``-O3``\n",
            "- - a\n  - b\n- c\n",
            "1. - a\n   - b\n",
            "- 1. a\n  2. b\n",
            "- - - a\n    - b\n",
        ],
    )
    def test_markdown_renderer_list_first_in_list_item(self, text):
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert marko.convert(rerendered) == marko.convert(text)

    @pytest.mark.parametrize("separator", ["\v", "\x85", "\u2028", "\u2029"])
    @pytest.mark.parametrize(
        "template",
        [
            "```\na{}b\n```\n",
            "    a{}b\n",
            "> ```\n> a{}b\n> ```\n",
            ">     a{}b\n",
            "- ```\n  a{}b\n  ```\n",
            "- item\n\n      a{}b\n",
        ],
    )
    def test_markdown_renderer_preserves_code_block_separators(
        self, separator, template
    ):
        text = template.format(separator)
        markdown = marko.Markdown(renderer=MarkdownRenderer)

        rerendered = markdown(text)

        assert separator in rerendered
        assert marko.convert(rerendered) == marko.convert(text)
        assert markdown(rerendered) == rerendered

    @pytest.mark.parametrize(
        "text",
        [
            "`code`",
            "``a`b``",
            "``` ``x`` ```",
            "````a`b``c```d````",
            "`` ` ``",
            "```` ``` ````",
            "`` `a` ``",
            "`  a  `",
            "` a`",
            "`a `",
            "`   `",
        ],
    )
    def test_markdown_renderer_code_span_roundtrip(self, text):
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        rerendered = markdown(text)
        assert rerendered == text + "\n"
        assert marko.convert(rerendered) == marko.convert(text)

    def test_markdown_renderer_preserve_link_refs(self):
        text = textwrap.dedent("""\
            This is a [link ref][1], [1] and a [link](abc "title").
            This is a footnote [^1].

            [1]: def
            [^1]: ghi
            """)
        markdown = marko.Markdown(renderer=MarkdownRenderer, extensions=["footnote"])
        rerendered = markdown.convert(text)
        assert rerendered == text

    @pytest.mark.parametrize(
        "text",
        [
            "a[^1]\n\n[^1]: note\n\n    cont\n",
            "a[^1]\n\n[^1]: note\n\n    cont\n\n    more\n",
            "a[^1]\n\n[^1]: note\n\n    > quote\n\n        code\n",
            "a[^1]\n\n> [^1]: note\n>\n>     cont\n",
            "- [^1]: note\n\n      cont\n\n  after[^1]\n",
            "- a[^1]\n- [^1]: note\n\n      cont\n",
        ],
    )
    def test_markdown_renderer_footnote_def_blocks(self, text):
        # The blocks of a footnote after the first one are indented: written
        # without the indent, they ended the footnote.
        html = marko.Markdown(extensions=["footnote"])
        markdown = marko.Markdown(renderer=MarkdownRenderer, extensions=["footnote"])
        rerendered = markdown.convert(text)
        assert rerendered == text
        assert html.convert(rerendered) == html.convert(text)

    @pytest.mark.parametrize("image", [False, True])
    @pytest.mark.parametrize("title", ["", ' "A title"'])
    @pytest.mark.parametrize(
        "destination",
        [
            "plain.pdf",
            "<my file.pdf>",
            "<my\tfile.pdf>",
            r"foo\)bar",
            r"foo\(bar",
            "foo(bar)",
            r"foo\\*bar",
            r"foo\\bar",
            r"foo\<bar\>",
            r"<my file\>name.pdf>",
            "<>",
            "file&amp;name.pdf",
            r"file\&amp;name.pdf",
        ],
    )
    def test_markdown_renderer_link_destinations(self, image, title, destination):
        text = f"{'!' if image else ''}[doc]({destination}{title})"
        markdown = marko.Markdown(renderer=MarkdownRenderer)
        expected = marko.convert(text)
        assert ("<img " if image else "<a ") in expected

        rerendered = markdown(text)
        assert marko.convert(rerendered) == expected
        assert markdown(rerendered) == rerendered


class TestExtension:
    def test_extension_use(self):
        markdown = marko.Markdown(extensions=["footnote", "toc"])

        assert len(markdown._extra_elements) == 3
        assert len(markdown._renderer_mixins) == 2
        assert hasattr(markdown._renderer_mixins[1], "render_footnote_def")

    def test_extension_setup(self):
        markdown = marko.Markdown()
        markdown.use("footnote")

        markdown.convert("abc")
        with pytest.raises(marko.SetupDone, match="Unable to register more extensions"):
            markdown.use("toc")

        assert hasattr(markdown.renderer, "render_footnote_def")

    def test_extension_override(self):
        class MyRendererMixin:
            def render_paragraph(self, element):
                return "foo bar"

        my_extension = marko.MarkoExtension(renderer_mixins=[MyRendererMixin])

        markdown = marko.Markdown(extensions=["gfm", my_extension])
        out = markdown.convert("hello world\n")
        assert out == "foo bar"

    def test_extension_override_element(self):
        class MyHeading(block.Heading):
            override = True

        my_extension = marko.MarkoExtension(elements=[MyHeading])

        markdown = marko.Markdown(extensions=[my_extension])
        markdown._setup_extensions()
        assert markdown.parser.block_elements["Heading"] is MyHeading
        assert markdown.parser.block_elements["Heading"].get_type() == "Heading"

    def test_extension_override_non_base_element(self):
        class MyHeading(block.BlockElement):
            override = True

        my_extension = marko.MarkoExtension(elements=[MyHeading])

        markdown = marko.Markdown(extensions=[my_extension])
        markdown._setup_extensions()
        assert markdown.parser.block_elements["MyHeading"] is MyHeading
        assert markdown.parser.block_elements["MyHeading"].get_type() == "MyHeading"

    def test_extension_with_illegal_element(self):
        my_extension = marko.MarkoExtension(elements=[object])  # type: ignore

        markdown = marko.Markdown(extensions=[my_extension])
        with pytest.raises(TypeError, match="The element should be a subclass of"):
            markdown.convert("hello world\n")

    def test_no_delegate_render_methods(self):
        class RendererMixin:
            def render_paragraph(self, element):
                return "ohohohohohoh"

        my_extension = marko.MarkoExtension(renderer_mixins=[RendererMixin])

        markdown = marko.Markdown(renderer=ASTRenderer, extensions=[my_extension])
        res = markdown.convert("Hello world")
        paragraph = res["children"][0]
        assert isinstance(paragraph, dict)
        assert paragraph["element"] == "paragraph"

        raw_text = paragraph["children"][0]
        assert raw_text["children"] == "Hello world"

    def test_gfm_markdown_renderer(self):
        text = textwrap.dedent("""\
            ## TODO

            - [x] Shopping[^1]
            - [ ] ~~Study~~

            ## Table

            | Item | Price |
            | ---- | ----- |
            | Apple | $1 |
            | Orange | $2 |

            > [!CAUTION]
            > Upcoming bugs

            [^1]: go to https://example.com
            """)

        md = marko.Markdown(extensions=["gfm", "footnote"], renderer=MarkdownRenderer)
        res = md.convert(text)
        assert res == text

    @pytest.mark.parametrize(
        "text, soft",
        [
            ("foo\\\\\nbar", [True]),
            ("foo\\\\\\\nbar", [False]),
            ("foo\\\\\\\\\nbar", [True]),
            ("foo\\\nbar", [False]),
            ("foo\\\\\nbar\\\nbaz", [True, False]),
        ],
    )
    def test_line_break_after_escaped_backslash(self, text, soft):
        # An escaped backslash is a literal and cannot start a hard line break.
        doc = marko.parse(text)
        breaks = [
            c.soft
            for c in doc.children[0].children
            if isinstance(c, marko.inline.LineBreak)
        ]
        assert breaks == soft

    def test_paragraph_breaking_element(self):
        class CustomElement(block.BlockElement):
            breaks_paragraph = True
            pattern = re.compile(r" {,3}@broken (.*)", flags=re.MULTILINE)

            def __init__(self, match: re.Match[str]) -> None:
                self.inline_body = match.group(1).strip()

            @classmethod
            def match(cls, source: Source) -> re.Match[str] | None:
                return source.expect_re(cls.pattern)

            @classmethod
            def parse(cls, source: Source) -> re.Match[str] | None:
                m = source.match
                source.consume()
                return m

        my_extension = marko.MarkoExtension(elements=[CustomElement])

        text = textwrap.dedent("""
            some text that is
            @broken by a custom element
            """)

        md = marko.Markdown(extensions=[my_extension])
        res = md.parse(text)

        assert len(res.children) == 4
        assert isinstance(res.children[0], block.BlankLine)
        assert isinstance(res.children[1], block.Paragraph)
        assert isinstance(res.children[2], CustomElement)
        assert isinstance(res.children[3], block.BlankLine)


def test_block_children_are_not_shared_between_elements():
    from marko.inline import RawText

    first = block.Paragraph([])
    first.children.append(RawText("Some Text"))
    second = block.Paragraph([])
    assert len(first.children) == 1
    assert len(second.children) == 0


@pytest.mark.parametrize(
    "text, html",
    [
        ("[a `]`](/u)", '<a href="/u">a <code>]</code></a>'),
        ("[a `[`](/u)", '<a href="/u">a <code>[</code></a>'),
        ("[a ``]`` b](/u)", '<a href="/u">a <code>]</code> b</a>'),
        ("[`]`][x]\n\n[x]: /u", '<a href="/u"><code>]</code></a>'),
        ("![a `]`](/i)", '<img src="/i" alt="a ]" />'),
        ("[a `]](/u)", "[a `]](/u)"),
        ("[a ]](/u)", "[a ]](/u)"),
    ],
)
def test_bracket_in_code_span_of_link_text(text, html):
    # A bracket inside a code span is code and does not unbalance the link text.
    assert marko.convert(text).strip() == f"<p>{html}</p>"


@pytest.mark.parametrize(
    "text",
    ["# # #\n", "# Title # #\n", "## \\# #\n", "Issue #\n---\n", "C ##\n===\n"],
)
def test_markdown_renderer_heading_trailing_hash(text):
    # Trailing "#"s of the content must not turn into a closing sequence.
    markdown = marko.Markdown(renderer=MarkdownRenderer)
    assert marko.convert(markdown(text)) == marko.convert(text)
