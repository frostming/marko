import time

import pytest

from marko import Markdown


class TestFootnote:
    def setup_method(self):
        self.markdown = Markdown()
        self.markdown.use("footnote")

    def test_footnote(self):
        result = self.markdown("this is a footnote[^1].\n\n[^1]: foo\n")
        assert '<sup class="footnote-ref"' in result
        assert 'foo<a href="#fnref-1" class="footnote">&#8617;</a>' in result

    @pytest.mark.parametrize("body", ["Detail.", "- Detail."])
    @pytest.mark.parametrize(
        "label, escaped",
        [
            ("chapter one", "chapter%20one"),
            (r"section\g", "section%5Cg"),
            ('double"quote', "double%22quote"),
        ],
    )
    def test_footnote_backlink_escapes_label(self, body, label, escaped):
        result = self.markdown(f"Example[^{label}]\n\n[^{label}]: {body}\n")
        assert f'id="fnref-{escaped}"' in result
        assert f'<a href="#fnref-{escaped}" class="footnote">' in result

    def test_consecutive_footnote_defs(self):
        # A definition on the line after another definition starts a new
        # footnote instead of continuing the previous one's paragraph.
        result = self.markdown("a[^1] b[^2]\n\n[^1]: one\n[^2]: two\n")
        assert '<a href="#fn-1">1</a>' in result
        assert '<a href="#fn-2">2</a>' in result
        assert '<li id="fn-1">\n<p>one' in result
        assert '<li id="fn-2">\n<p>two' in result
        assert "[^2]: two" not in result

    def test_footnote_def_after_indented_continuation(self):
        result = self.markdown("a[^1] b[^2]\n\n[^1]: one\n    cont\n[^2]: two\n")
        assert "<p>one\ncont" in result
        assert '<li id="fn-2">\n<p>two' in result

    def test_consecutive_footnote_defs_in_blockquote(self):
        result = self.markdown("> a[^1]\n>\n> [^1]: one\n> [^2]: two\n\nb[^2]\n")
        assert '<a href="#fn-2">2</a>' in result
        assert '<li id="fn-2">\n<p>two' in result

    def test_footnote_ref_in_image_alt_text(self):
        result = self.markdown("![a[^x]b](/img.png)\n\n[^x]: note\n")
        assert '<img src="/img.png" alt="ab" />' in result

    def test_failed_render_does_not_leave_footnote_labels(self):
        doc = self.markdown.parse("a[^x]\n\n![alt](/a.png)\n\n[^x]: note\n")

        def fail(element):
            raise ValueError("render failed")

        self.markdown.renderer.render_image = fail
        with pytest.raises(ValueError):
            self.markdown.render(doc)
        del self.markdown.renderer.render_image

        result = self.markdown("b[^y]\n\n[^y]: other\n")
        assert '<a href="#fn-y">1</a>' in result
        assert 'id="fn-x"' not in result

    @pytest.mark.parametrize("sep", ["\t", " \t", "  "])
    def test_footnote_def_with_tab_after_marker(self, sep):
        # The prefix used to be the raw marker text, which never matches the line
        # with tabs expanded, and the parse looped forever.
        result = self.markdown(f"x[^a]\n\n[^a]:{sep}b\n\tc\n")
        assert "<p>b\nc" in result

    def test_footnote_label_does_not_cross_lines(self):
        # A footnote definition starts on one line; this is a link reference
        # definition instead. It used to loop forever.
        result = self.markdown("[^a\nb]: c\n\nx[^a\nb]\n")
        assert result == '<p>x<a href="c">^a\nb</a></p>\n'

    @pytest.mark.parametrize(
        "make, depth",
        [
            (lambda d: "[^a]: " * d + "b\n\n[^a]\n", 24),
            (lambda d: "[^a]: - " * d + "b\n\n" + "   " * d + "c\n\n[^a]\n", 16),
        ],
    )
    def test_nested_footnote_defs_scale_polynomially(self, make, depth):
        # Each level's continuation prefix " {1,4}" used to be retried in every
        # split of the spaces between levels, exponential in the depth.
        def best_of_three(d):
            best = float("inf")
            for _ in range(3):
                start = time.perf_counter()
                self.markdown(make(d))
                best = min(best, time.perf_counter() - start)
            return best

        ratio = best_of_three(depth * 2) / best_of_three(depth)
        assert ratio < 8, f"2x the depth took {ratio:.1f}x the time"

    @pytest.mark.parametrize("char", ["a", "\t"])
    def test_long_label_with_nested_lists_scales_linearly(self, char):
        # Mapping a prefix end back into the line used to expand every slice of
        # the line, once per nested level.
        def best_of_three(n):
            best = float("inf")
            for i in range(3):
                # A new label each time, so no cached prefix match is reused.
                text = f"[^{i}{char * n}]: " + "- " * 100 + "x\n"
                start = time.perf_counter()
                self.markdown(text)
                best = min(best, time.perf_counter() - start)
            return best

        ratio = best_of_three(4000) / best_of_three(1000)
        assert ratio < 8, f"4x the label took {ratio:.1f}x the time"

    def test_non_footnote(self):
        result = self.markdown("foo[^1]")
        assert result.rstrip() == "<p>foo[^1]</p>"


class TestToc:
    def setup_method(self):
        self.markdown = Markdown()
        self.markdown.use("toc")

    def test_render_toc(self):
        content = "# Foo\n## Foobar\n## Foofooz\n# Bar\n"
        result = self.markdown(content)
        assert '<h1 id="foo">Foo</h1>' in result
        toc = self.markdown.renderer.render_toc()
        assert '<ul>\n<li><a href="#foo">Foo</a></li>' in toc
        assert '<ul>\n<li><a href="#foobar">Foobar</a></li>' in toc

    def test_render_toc_exceeding_maxdepth(self):
        content = "#### Foobar\n"
        self.markdown(content)
        toc = self.markdown.renderer.render_toc()
        assert '<li><a href="#foobar">Foobar</a></li>' in toc
        content = "# Foo\n#### Foobar\n"
        self.markdown(content)
        toc = self.markdown.renderer.render_toc()
        assert '<li><a href="#foo">Foo</a></li>' in toc
        assert '<li><a href="#foobar">Foobar</a></li>' not in toc

    def test_render_toc_replace_tags(self):
        from marko.ext.toc import make_extension as Toc

        markdown = Markdown(extensions=[Toc("<div>", "</div>")])
        content = "#### Foobar\n"
        markdown(content)
        toc = markdown.renderer.render_toc()
        assert "<div>\n" in toc
        assert "</div>\n" in toc


class TestPangu:
    def setup_method(self):
        self.markdown = Markdown()
        self.markdown.use("pangu")

    def test_render_pangu(self):
        content = "中国2018年"
        result = self.markdown(content)
        assert (
            result
            == '<p>中国<span class="pangu"></span>2018<span class="pangu"></span>年</p>\n'
        )

    def test_chinese_punctuations(self):
        content = "你好：中国。"
        result = self.markdown(content)
        assert result == "<p>你好：中国。</p>\n"


class TestCodeHilite:
    def setup_method(self):
        self.markdown = Markdown(extensions=["codehilite"])

    def test_render_fenced_code(self):
        content = '```python\nprint("hello")\n```'
        assert '<div class="highlight">' in self.markdown(content)
        content = '```foobar\nprint("hello")\n```'
        # Fallback to normal output.
        assert '<div class="highlight">' in self.markdown(content)

    def test_render_code_block(self):
        content = '    print("hello")\n'
        assert '<div class="highlight">' in self.markdown(content)

    def test_codehilite_options(self):
        from marko.ext.codehilite import make_extension

        markdown = Markdown(extensions=[make_extension(linenos="table")])
        content = '```python\nprint("hello")\n```'
        assert '<table class="highlighttable">' in markdown(content)

    def test_render_code_block_with_extra(self):
        content = '```python filename="test.py"\nprint("hello")\n```'
        assert '<span class="filename">test.py</span>' in self.markdown(content)

    def test_info_string_cannot_write_files(self, tmp_path):
        target = tmp_path / "written.css"
        content = f'```python full=true,cssfile="{target}"\nprint("hello")\n```'
        result = self.markdown(content)
        assert not target.exists()
        assert "<html" not in result

    @pytest.mark.parametrize(
        "extra",
        [
            'title="<script>"',
            'prestyles="\\"><script>"',
            'classprefix="<x>"',
            'cssclass="<x>"',
            'filename="<script>"',
            "linenostep=0",
            "linenos=true,linenostep=0",
            pytest.param("hl_lines=" + "9" * 5000, id="huge-int"),
            pytest.param("hl_lines=" + "[" * 10000, id="deep-nesting"),
            'hl_lines="1 x"',
        ],
    )
    def test_info_string_options_are_checked(self, extra):
        content = f'```python {extra}\nprint("hello")\n```'
        result = self.markdown(content)
        assert '<div class="highlight">' in result
        assert "<script>" not in result
        assert "<x>" not in result

    def test_info_string_allowed_options(self):
        content = (
            '```python linenos="table",hl_lines=[2],linenostart=3\n' "a = 1\nb = 2\n```"
        )
        result = self.markdown(content)
        assert '<table class="highlighttable">' in result
        assert '<span class="hll">' in result
        assert ">3<" in result.replace(" ", "")


class TestGFMAlert:
    def setup_method(self):
        from marko import Markdown
        from marko.ast_renderer import ASTRenderer
        from marko.ext.gfm import GFM

        self.md_ast = Markdown(renderer=ASTRenderer, extensions=[GFM])
        self.md_html = Markdown(extensions=[GFM])

    @pytest.mark.parametrize(
        "alert_type", ["WARNING", "CAUTION", "TIP", "warning", "Caution"]
    )
    def test_alert_ast(self, alert_type):
        text = f"> [!{alert_type}]\n> Foo bar\n> Bar\n"
        ast = self.md_ast(text)
        admon = ast["children"][0]
        assert admon["element"] == "alert"
        assert admon["alert_type"] == alert_type.upper()
        inner = admon["children"][0]["children"]
        assert inner[0]["children"] == "Foo bar"
        assert inner[1]["element"] == "line_break"
        assert inner[2]["children"] == "Bar"

    @pytest.mark.parametrize(
        "alert_type", ["WARNING", "CAUTION", "TIP", "warning", "Caution"]
    )
    def test_alert_html(self, alert_type):
        text = f"> [!{alert_type}]\n> Foo bar\n> Bar\n"
        html = self.md_html(text)
        assert f'<blockquote class="alert alert-{alert_type.lower()}">' in html
        assert f"<p>{alert_type.title()}</p>" in html
        assert "<p>Foo bar\nBar</p>" in html

    def test_alert_disallow_content_on_header_line(self):
        text = "> [!NOTE] This is not allowed.\n> Foo bar\n"
        html = self.md_html(text)
        # Should be treated as a normal blockquote.
        assert "<blockquote>\n<p>[!NOTE] This is not allowed." in html


class TestGFMTableLlistElement:
    def setup_method(self):
        from marko import Markdown
        from marko.ext.gfm import GFM
        from marko.md_renderer import MarkdownRenderer

        self.md_md = Markdown(renderer=MarkdownRenderer, extensions=[GFM])

    def test_render_table_in_list_indented(self):
        text = "- Item.\n\n  |foo|bar|\n  |---|---|\n  |foo|bar|"
        md = self.md_md(text)
        assert md == "- Item.\n\n  | foo | bar |\n  | --- | --- |\n  | foo | bar |\n"

    @pytest.mark.parametrize(
        "text, expected",
        [
            ("foo\n    # bar\n", "foo\n\\# bar\n"),
            ("> foo\n    - bar\n", "> foo\n\\- bar\n"),
            ("- [ ] foo\n      ***\n", "- [ ] foo\n\\*\\*\\*\n"),
        ],
    )
    def test_render_paragraph_continuation_block_start(self, text, expected):
        # The GFM paragraph escapes a block marker on a continuation line too.
        md = self.md_md(text)
        assert md == expected
        html = Markdown(extensions=["gfm"])
        assert html(md) == html(text)

    @pytest.mark.parametrize(
        "text",
        [
            "www.commonmark.org\n",
            "Visit www.commonmark.org/help for more information.\n",
            "Visit www.commonmark.org.\n",
            "www.google.com/search?q=Markup+(business)))\n",
            "(www.google.com/search?q=Markup+(business))\n",
            "www.google.com/search?q=commonmark&hl;\n",
            "www.commonmark.org/he<lp\n",
            "foo@bar.baz\n",
            "a.b-c_d@a.b\n\na.b-c_d@a.b.\n\na.b-c_d@a.b-\n\na.b-c_d@a.b_\n",
            "hello@mail+xyz.example isn't valid, but hello+xyz@mail.example is.\n",
            "http://commonmark.org\n",
            "**www.commonmark.org is great**\n",
        ],
    )
    def test_render_url_keeps_original_text(self, text):
        # A GFM bare autolink must re-render as the matched text, not as the
        # normalized destination, or the link text changes (and email
        # addresses get mangled) on the next parse. See #325.
        rerendered = self.md_md(text)
        assert rerendered == text
        html = Markdown(extensions=["gfm"])
        assert html(rerendered) == html(text)
        assert self.md_md(rerendered) == rerendered


class TestGFMTable:
    def setup_method(self):
        from marko.ext.gfm import gfm

        self.gfm = gfm

    @pytest.mark.parametrize(
        "template",
        ["a{ws}b", "a{ws}b|", "|a{ws}b|\n|-|\n", "|a|\n|-|\n|a{ws}b\n"],
    )
    def test_whitespace_run_in_row_scales_linearly(self, template):
        import time

        def best_of_three(text):
            best = float("inf")
            for _ in range(3):
                start = time.perf_counter()
                self.gfm.convert(text)
                best = min(best, time.perf_counter() - start)
            return best

        small = template.format(ws=" " * 5000)
        large = template.format(ws=" " * 20000)
        ratio = best_of_three(large) / best_of_three(small)
        assert ratio < 8, f"4x the whitespace took {ratio:.1f}x the time"

    def test_cells_are_stripped(self):
        html = self.gfm.convert("| a \\| b |\tc\t|\n|-|-|\n|  x  |  |\n")
        assert "<th>a | b</th>" in html
        assert "<th>c</th>" in html
        assert "<td>x</td>" in html
        assert "<td></td>" in html


class TestGFMLimits:
    def setup_method(self):
        self.md_html = Markdown(extensions=["gfm"])

    def test_table_padding_is_capped(self, monkeypatch):
        from marko.ext.gfm.elements import Table

        monkeypatch.setattr(Table, "MAX_AUTOCOMPLETED_CELLS", 4)
        text = "|a|b|c|\n|-|-|-|\n|x|\n|y|\n|z|\n"
        html = self.md_html(text)
        # The third short row would pad past the cap, so the table ends there.
        assert html.count("<td></td>") == 4
        assert html.endswith("</tbody></table><p>|z|</p>\n")
        # The count is per document.
        assert self.md_html(text) == html

    def test_wide_table_with_short_rows_is_bounded(self):
        from marko.ext.gfm.elements import Table

        cols = 800
        text = "|" + "a|" * cols + "\n|" + "-|" * cols + "\n" + "x\n" * cols
        html = self.md_html(text)
        assert html.count("<td></td>") <= Table.MAX_AUTOCOMPLETED_CELLS

    @pytest.mark.parametrize(
        "text, html",
        [
            ("!foo_bar@x.com", '!foo_<a href="mailto:bar@x.com">bar@x.com</a>'),
            ("a@b.c_d@e.com", 'a@b.c_<a href="mailto:d@e.com">d@e.com</a>'),
            ("a@b_c.d.x@e.com", '<a href="mailto:a@b_c.d">a@b_c.d</a>.x@e.com'),
            (
                "http://a.com/x_y@b.com z_w@c.org",
                '<a href="http://a.com/x_y@b.com">http://a.com/x_y@b.com</a> '
                '<a href="mailto:z_w@c.org">z_w@c.org</a>',
            ),
        ],
    )
    def test_email_autolink_start(self, text, html):
        assert self.md_html(text) == f"<p>{html}</p>\n"

    def test_email_autolink_scales_linearly(self):
        def best_of_three(n):
            text = "a_." * n + "@" + "a_." * n + "-"
            best = float("inf")
            for _ in range(3):
                start = time.perf_counter()
                self.md_html(text)
                best = min(best, time.perf_counter() - start)
            return best

        ratio = best_of_three(400) / best_of_three(100)
        assert ratio < 8, f"4x the text took {ratio:.1f}x the time"

    @pytest.mark.parametrize(
        "text, html",
        [
            ("<title>\n<title>\n", "&lt;title>\n&lt;title>\n"),
            (
                "<style>p{color:red;}</style>\n*foo*\n",
                "&lt;style>p{color:red;}&lt;/style>\n<p><em>foo</em></p>\n",
            ),
            (
                "<div>\n  <SCRIPT>x</Script>\n</div>\n",
                "<div>\n  &lt;SCRIPT>x&lt;/Script>\n</div>\n",
            ),
            ("a <xmp>b</xmp> <em>c</em>\n", "<p>a &lt;xmp>b&lt;/xmp> <em>c</em></p>\n"),
        ],
    )
    def test_tagfilter_opening_and_closing_tags(self, text, html):
        assert self.md_html(text) == html

    def test_tagfilter_scales_linearly(self):
        def best_of_three(n):
            text = "<div>" + " " * n + "x\n"
            best = float("inf")
            for _ in range(3):
                start = time.perf_counter()
                self.md_html(text)
                best = min(best, time.perf_counter() - start)
            return best

        ratio = best_of_three(16000) / best_of_three(4000)
        assert ratio < 8, f"4x the spaces took {ratio:.1f}x the time"
