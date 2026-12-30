# mypy: disable-error-code="no-redef"
"""
Footnotes extension
~~~~~~~~~~~~~~~~~~~

Enable footnotes parsing and renderering in Marko.

Usage::

    from marko import Markdown

    text = 'Foo[^1]\\n\\n[^1]: This is a footnote.\\n'
    markdown = Markdown(extensions=['footnote'])
    print(markdown(text))

"""

from __future__ import annotations

import re

from marko import HTMLRenderer, block, helpers, inline
from marko.md_renderer import MarkdownRenderer


class Document(block.Document):
    def __init__(self):
        super().__init__()
        self.footnotes = {}


class FootnoteDef(block.BlockElement):
    pattern = re.compile(r" {,3}\[\^([^\]\n]+)\]:[^\n\S]*(?=\S| {4})")
    priority = 6
    breaks_paragraph = True

    def __init__(self, match, prefix=None):
        self.label = helpers.normalize_label(match.group(1))
        self._prefix = re.escape(match.group()) if prefix is None else prefix
        self._second_prefix = r" {1,4}"

    @classmethod
    def match(cls, source):
        m = source.expect_re(cls.pattern)
        if m is None:
            return None
        # Prefixes are matched against the line with tabs expanded, so the prefix
        # of the first line is the marker as it reads in that expanded line.
        line = source.next_line(require_prefix=False)
        source.match = m
        expanded = line.expandtabs(4)
        outer = helpers.compile_prefix(source.prefix).match(expanded)
        start = outer.end() if outer else 0
        end = len(line[: m.end() - source.pos].expandtabs(4))
        marker = expanded[start:end]
        # The rest of a tab the outer prefix ended inside counts as indentation.
        if len(marker) - len(marker.lstrip(" ")) > 3:
            return None
        source.context.footnote_prefix = re.escape(marker)
        return m

    @classmethod
    def parse(cls, source):
        state = cls(source.match, source.context.footnote_prefix)
        with source.under_state(state):
            state.children = source.parser.parse_source(source)
        source.root.footnotes[state.label] = state
        return state


class FootnoteRef(inline.InlineElement):
    pattern = re.compile(r"\[\^([^\]]+)\]")
    priority = 6

    def __init__(self, match):
        self.label = helpers.normalize_label(match.group(1))

    @classmethod
    def find(cls, text, *, source):
        for match in super().find(text, source=source):
            label = helpers.normalize_label(match.group(1))
            if label in source.root.footnotes:
                yield match


class FootnoteRendererMixin:
    def __init__(self):
        super().__init__()
        self.footnotes = []

    def __enter__(self):
        # Start each render with no labels, even if an earlier render on this
        # instance raised before render_document could clear them.
        self.footnotes = []
        return super().__enter__()

    @helpers.render_dispatch(HTMLRenderer)
    def render_footnote_ref(self, element):
        if element.label not in self.footnotes:
            self.footnotes.append(element.label)
        idx = self.footnotes.index(element.label) + 1
        return (
            f'<sup class="footnote-ref" id="fnref-{self.escape_url(element.label)}">'
            f'<a href="#fn-{self.escape_url(element.label)}">{idx}</a></sup>'
        )

    @render_footnote_ref.dispatch(MarkdownRenderer)
    def render_footnote_ref(self, element):
        return f"[^{element.label}]"

    @helpers.render_dispatch(HTMLRenderer)
    def render_footnote_def(self, element):
        return ""

    @render_footnote_def.dispatch(MarkdownRenderer)
    def render_footnote_def(self, element):
        # The blocks after the first one are indented, as the ones of a list item
        with self.container(f"[^{element.label}]: ", "    "):
            result = self.render_children(element)
        self._prefix = self._second_prefix
        return result

    def _render_footnote_def(self, element):
        children = self.render_children(element).rstrip()
        back = f'<a href="#fnref-{self.escape_url(element.label)}" class="footnote">&#8617;</a>'
        if children.endswith("</p>"):
            children = re.sub(r"</p>$", f"{back}</p>", children)
        else:
            children = f"{children}<p>{back}</p>\n"
        return f'<li id="fn-{self.escape_url(element.label)}">\n{children}</li>\n'

    @helpers.render_dispatch((HTMLRenderer, MarkdownRenderer))
    def render_document(self, element):
        text = self.render_children(element)
        items = [self.root_node.footnotes[label] for label in self.footnotes]
        if not items or not isinstance(self, HTMLRenderer):
            return text
        children = "".join(self._render_footnote_def(item) for item in items)
        footnotes = f'<div class="footnotes">\n<ol>\n{children}</ol>\n</div>\n'
        self.footnotes = []
        return text + footnotes


def make_extension():
    return helpers.MarkoExtension(
        elements=[Document, FootnoteDef, FootnoteRef],
        renderer_mixins=[FootnoteRendererMixin],
    )
