"""
Block level elements
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from re import Match
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from . import inline, inline_parser, patterns
from .element import Element, _SourceMap
from .helpers import (
    compile_prefix,
    find_next,
    normalize_label,
    partition_by_spaces,
    raw_index_of_column,
)

if TYPE_CHECKING:
    from .source import Source

__all__ = (
    "BlankLine",
    "CodeBlock",
    "Document",
    "FencedCode",
    "HTMLBlock",
    "Heading",
    "LinkRefDef",
    "List",
    "ListItem",
    "Paragraph",
    "Quote",
    "SetextHeading",
    "ThematicBreak",
)


class BlockElement(Element):
    """Any block element should inherit this class"""

    #: An attribute to hold the children
    children: Sequence[Element]
    #: Use to denote the precedence in parsing
    priority = 5
    #: if True, it won't be included in parsing process but produced by other elements
    #: other elements instead.
    virtual = False
    #: If not empty, the body needs to be parsed as inline elements
    inline_body: str = ""
    #: If true, will replace the element which it derives from.
    override = False
    #: If true, the element can break (end) a Paragraph block.
    breaks_paragraph = False
    _prefix = ""

    def __new__(cls, *args: Any, **kwargs: Any) -> BlockElement:
        # Give each element its own list so that mutating one element's
        # children can't leak into the others.
        self = super().__new__(cls)
        self.children = []
        return self

    @classmethod
    def match(cls, source: Source) -> Any:
        """Test if the source matches the element at current position.
        The source should not be consumed in the method unless you have to.

        :param source: the ``Source`` object of the content to be parsed
        """
        raise NotImplementedError()

    @classmethod
    def parse(cls, source: Source) -> Any:
        """Parses the source. This is a proper place to consume the source body and
        return an element or information to build one. The information tuple will be
        passed to ``__init__`` method afterwards. Inline parsing, if any, should also
        be performed here.

        :param source: the ``Source`` object of the content to be parsed
        """
        raise NotImplementedError()

    def __lt__(self, o: BlockElement) -> bool:
        return self.priority < o.priority


class Document(BlockElement):
    """Document node element."""

    _prefix = ""
    virtual = True

    def __init__(self) -> None:
        self.children = []
        self.link_ref_defs: dict[str, tuple[str, str]] = {}


class _ParsedLines(list[str]):
    """Paragraph lines with their prefix-aware source offsets."""

    def __init__(self, lines: Sequence[str], line_starts: Sequence[int]) -> None:
        super().__init__(lines)
        self.line_starts = list(line_starts)


def _is_blank_line(line: str) -> bool:
    return not line.strip(" \t\n")


def _build_inline_positions(
    lines: Sequence[str], line_starts: Sequence[int]
) -> _SourceMap:
    """Build a parallel mapping from the indices of the inline body
    (i.e. the lines with leading whitespace stripped and joined) to the
    positions in the source text.
    """
    runs: list[tuple[int, int]] = []
    for i, (line, base) in enumerate(zip(lines, line_starts)):
        stripped = line.lstrip() if i == 0 else line.lstrip(" \t")
        leading = len(line) - len(stripped)
        runs.append((base + leading, len(stripped)))
    return _SourceMap(runs)


class BlankLine(BlockElement):
    """Blank lines"""

    priority = 5
    breaks_paragraph = True

    def __init__(self, start: int) -> None:
        self._anchor = start

    @classmethod
    def match(cls, source: Source) -> bool:
        line = source.next_line()
        return line is not None and _is_blank_line(line)

    @classmethod
    def parse(cls, source: Source) -> int:
        start = source.pos
        while not source.exhausted and cls.match(source):
            source.consume()
        return start


class Heading(BlockElement):
    """Heading element: (### Hello\n)"""

    priority = 6
    # The lazy content grows by a whole run of spaces or one other character at a
    # time. It never ends inside a run of spaces, and growing it one space at a
    # time would rescan the rest of the run for the closing sequence at each step,
    # quadratic in the length of the run.
    pattern = re.compile(
        r" {0,3}(#{1,6})((?=[ \t])(?:[ \t]+(?![ \t])|[^ \t\n])*?|[ \t]*)"
        r"(?:(?<=[ \t])(?<!\\)#+)?[ \t]*$\n?",
        flags=re.MULTILINE,
    )
    breaks_paragraph = True

    def __init__(self, match: Match[str]) -> None:
        self.level = len(match.group(1))
        self.inline_body = match.group(2).strip(" \t")
        group = match.group(2)
        start = match.start(2)
        a = 0
        while a < len(group) and group[a] in " \t":
            a += 1
        b = len(group)
        while b > a and group[b - 1] in " \t":
            b -= 1
        self._inline_positions = _SourceMap([(start + a, b - a)])

    @classmethod
    def match(cls, source: Source) -> Match[str] | None:
        return source.expect_re(cls.pattern)

    @classmethod
    def parse(cls, source: Source) -> Match[str] | None:
        m = source.match
        source.consume()
        return m


class SetextHeading(BlockElement):
    """Setext heading: (Hello\n===\n)

    It can only be created by Paragraph.parse.
    """

    virtual = True

    def __init__(self, lines: list[str]) -> None:
        line_starts = getattr(lines, "line_starts", None)
        underline = lines.pop()
        self.level = 1 if underline.strip()[0] == "=" else 2
        self.inline_body = "".join(line.lstrip() for line in lines).strip()
        if line_starts is not None:
            self._inline_positions = _build_inline_positions(
                lines, line_starts[: len(lines)]
            )[: len(self.inline_body)]


class CodeBlock(BlockElement):
    """Indented code block: (    this is a code block\n)"""

    priority = 4

    def __init__(self, lines: str) -> None:
        self.children = [inline.RawText(lines, False)]
        self.lang = ""
        self.extra = ""

    @classmethod
    def match(cls, source: Source) -> str:
        line = source.next_line(False)
        prefix = source.prefix + " {4}"
        if isinstance(source.state, Quote):
            # requires five spaces to prefix
            prefix = source.prefix[: -len(Quote._prefix)] + r" {,3}>[^\n\S] {4}"
        line = cls.strip_prefix(line, prefix)
        source.context.code_line = line
        return line

    @classmethod
    def parse(cls, source: Source) -> str:
        prefix = source.prefix + " {4}"
        lines = [source.context.code_line]
        source.consume()
        source.anchor()
        while not source.exhausted:
            line = source.next_line()
            if line is not None and _is_blank_line(line):
                source.consume()
                stripped_line = cls.strip_prefix(line, prefix)
                if stripped_line:
                    lines.append(stripped_line)
                else:
                    lines.append("\n")
            elif cls.match(source):
                lines.append(source.context.code_line)
                source.consume()
                source.anchor()
            else:
                source.reset()
                break
        # Blank lines following the code block are not part of it, even if they
        # carry more indentation than the code block prefix.
        while len(lines) > 1 and _is_blank_line(lines[-1]):
            lines.pop()
        return "".join(lines).rstrip("\n") + "\n"

    @staticmethod
    def strip_prefix(line: str, prefix: str) -> str:
        match = compile_prefix(prefix).match(line.expandtabs(4))
        if not match:
            return ""
        i, d = raw_index_of_column(line, match.end())
        if i < 0:
            return ""
        if d == 0:
            return line[i:]
        if line[i - 1] == "\t":
            # The part of the tab beyond the prefix is kept as spaces.
            return " " * d + line[i:]
        return line[i - 1 :]


class FencedCode(BlockElement):
    """Fenced code block: (```python\nhello\n```\n)"""

    priority = 7
    pattern = re.compile(r"( {,3})(`{3,}|~{3,})[^\n\S]*(.*?)$", re.MULTILINE)
    breaks_paragraph = True

    class ParseInfo(NamedTuple):
        prefix: str
        leading: str
        lang: str
        extra: str

    def __init__(self, match: tuple[str, str, str]) -> None:
        self.lang = inline.Literal.strip_backslash(match[0])
        self.extra = match[1]
        self.children = [inline.RawText(match[2], False)]

    @classmethod
    def match(cls, source: Source) -> Match[str] | None:
        m = source.expect_re(cls.pattern)
        if not m:
            return None
        prefix, leading, info = m.groups()
        if leading[0] == "`" and "`" in info:
            return None
        lang, _, extra = partition_by_spaces(info)
        source.context.code_info = cls.ParseInfo(prefix, leading, lang, extra)
        return m

    @classmethod
    def parse(cls, source: Source) -> tuple[str, str, str]:
        source.next_line()
        source.consume()
        lines = []
        parse_info: FencedCode.ParseInfo = source.context.code_info
        while not source.exhausted:
            line = source.next_line()
            if line is None:
                break
            source.consume()
            m = re.match(r" {,3}(~+|`+)[ \t]*$", line, flags=re.MULTILINE)
            if m and parse_info.leading in m.group(1):
                break

            prefix_len = source.match_prefix(parse_info.prefix, line)
            if prefix_len >= 0:
                line = line[prefix_len:]
            else:
                line = line.lstrip()
            if not line.endswith("\n"):
                line += "\n"
            lines.append(line)
        return parse_info.lang, parse_info.extra, "".join(lines)


class ThematicBreak(BlockElement):
    """Horizontal rules: (----\n)"""

    priority = 8
    pattern = re.compile(r" {,3}([-_*][ \t]*){3,}$\n?", flags=re.MULTILINE)

    @classmethod
    def match(cls, source: Source) -> bool:
        m = source.expect_re(cls.pattern)
        if not m:
            return False
        return len(set(re.sub(r"\s+", "", m.group()))) == 1

    @classmethod
    def parse(cls, source: Source) -> ThematicBreak:
        source.consume()
        return cls()


class HTMLBlock(BlockElement):
    """HTML blocks, parsed as it is"""

    priority = 5

    def __init__(self, lines: str) -> None:
        self.body = lines

    @classmethod
    def match(cls, source: Source) -> int | bool:
        source.context.html_end = None
        if not source.expect_re(r" {,3}<"):
            return False
        if source.expect_re(r"(?i) {,3}<(script|pre|style|textarea)[>\s]"):
            assert source.match
            source.context.html_end = re.compile(rf"(?i)</{source.match.group(1)}>")
            return 1
        if source.expect_re(r" {,3}<!--"):
            source.context.html_end = re.compile(r"-->")
            return 2
        if source.expect_re(r" {,3}<\?"):
            source.context.html_end = re.compile(r"\?>")
            return 3
        if source.expect_re(r" {,3}<![a-zA-Z]"):
            source.context.html_end = re.compile(r">")
            return 4
        if source.expect_re(r" {,3}<!\[CDATA\["):
            source.context.html_end = re.compile(r"\]\]>")
            return 5
        block_tag = r"(?:{})".format("|".join(patterns.tags))
        if source.expect_re(r"(?im) {,3}</?%s(?: +|/?>|$)" % block_tag):
            source.context.html_end = None
            return 6
        if source.expect_re(
            r"(?m) {,3}(<%(tag)s(?:%(attr)s)*[^\n\S]*/?>|</%(tag)s[^\n\S]*>)[^\n\S]*$"
            % {"tag": patterns.tag_name, "attr": patterns.attribute_no_lf}
        ):
            source.context.html_end = None
            return 7

        return False

    @classmethod
    def parse(cls, source: Source) -> str:
        lines = []
        while not source.exhausted:
            line = source.next_line()
            if line is None:
                break
            if not line.endswith("\n"):
                line += "\n"
            lines.append(line)
            if source.context.html_end is not None:
                if source.context.html_end.search(line):
                    source.consume()
                    break
            elif _is_blank_line(line):
                lines.pop()
                break
            source.consume()
        return "".join(lines)


class Paragraph(BlockElement):
    """A paragraph element"""

    priority = 1
    pattern = re.compile(r"[^\n]+$\n?", flags=re.MULTILINE)

    def __init__(self, lines: list[str]) -> None:
        str_lines = "".join(
            line.lstrip() if i == 0 else line.lstrip(" \t")
            for i, line in enumerate(lines)
        ).rstrip(" \t\n")
        self.inline_body = str_lines
        self._tight = False
        line_starts = getattr(lines, "line_starts", None)
        if line_starts is not None:
            self._inline_positions = _build_inline_positions(lines, line_starts)[
                : len(str_lines)
            ]

    @classmethod
    def match(cls, source: Source) -> bool:
        return source.expect_re(cls.pattern) is not None

    @staticmethod
    def is_setext_heading(line: str) -> bool:
        return re.match(r" {,3}(=+|-+)[ \t]*$", line) is not None

    @classmethod
    def break_paragraph(cls, source: Source, lazy: bool = False) -> bool:
        parser = source.parser
        prev_match = source.match
        try:
            elements = parser.block_elements.values()
            breaking_elements = [
                element for element in elements if element.breaks_paragraph
            ]
            if any(element.match(source) for element in breaking_elements):
                return True
            if (
                lazy
                and isinstance(source.state, List)
                and parser.block_elements["ListItem"].match(source)
            ):
                return True
            if parser.block_elements["List"].match(source):
                result = cast(
                    "type[ListItem]", parser.block_elements["ListItem"]
                ).parse_leading(source.next_line().rstrip(), 0)
                if lazy or (result[1][:-1] == "1" or result[1] in "*-+") and result[3]:
                    return True
            html_type = parser.block_elements["HTMLBlock"].match(source)
            if html_type and html_type != 7:
                return True
            if parser.block_elements["ThematicBreak"].match(source):
                if not lazy and cls.is_setext_heading(source.next_line()):
                    return False
                return True
            return False
        finally:
            source.match = prev_match

    @classmethod
    def parse(cls, source: Source) -> list[str] | SetextHeading:
        first_line = source.next_line()
        assert first_line is not None
        lines = _ParsedLines(
            [first_line],
            [source.match.start() if source.match else source.pos],
        )
        source.consume()
        end_parse = False
        while not source.exhausted and not end_parse:
            if cls.break_paragraph(source):
                break
            line = source.next_line()
            # the prefix is matched and not breakers
            if line:
                lines.append(line)
                lines.line_starts.append(
                    source.match.start() if source.match else source.pos
                )
                source.consume()
                if cls.is_setext_heading(line):
                    return cast(
                        "type[SetextHeading]",
                        source.parser.block_elements["SetextHeading"],
                    )(lines)
            else:
                # check lazy continuation, store the previous state stack
                states = source._states[:]
                # Drop the states whose prefixes cannot match the line at once: if
                # the prefix of the first k states matches, so does that of the
                # first k - 1, so the deepest match can be found by bisection
                # instead of trying every depth from the top.
                whole_line = source.next_line(require_prefix=False)
                low, high = 1, len(states) - 1
                while low < high:
                    mid = (low + high + 1) // 2
                    prefix = "".join(s._prefix for s in states[:mid])
                    if source.match_prefix(prefix, whole_line) >= 0:
                        low = mid
                    else:
                        high = mid - 1
                while len(source._states) > low + 1:
                    source.pop_state()
                while len(source._states) > 1:
                    source.pop_state()
                    next_line = source.next_line()
                    if next_line:
                        # matches the prefix, quit the loop
                        if cls.break_paragraph(source, True):
                            # stop the whole parsing
                            end_parse = True
                        else:
                            lines.append(next_line)
                            lines.line_starts.append(
                                source.match.start() if source.match else source.pos
                            )
                            source.consume()
                        break
                for state in states[len(source._states) :]:
                    source.push_state(state)
        return lines


class Quote(BlockElement):
    """block quote element: (> hello world)"""

    priority = 6
    breaks_paragraph = True
    # The space after ">" is taken whenever there is one, so that a line with fewer
    # ">" than the nesting depth fails at once instead of in 2 ** depth attempts
    _prefix = r" {,3}>(?:[^\n\S]|(?![^\n\S]))"

    @classmethod
    def match(cls, source: Source) -> Match[str] | None:
        m = source.expect_re(r" {,3}>")
        if m is None:
            return None
        # When the enclosing prefix ends inside a tab, the rest of that tab is not
        # part of the text matched above, and the ">" may sit too far in to open a
        # quote. Refuse it then, or the quote could not read its own first line and
        # the parse would never advance.
        line = source.next_line(require_prefix=False)
        source.match = m
        if source.match_prefix(source.prefix + cls._prefix, line) < 0:
            return None
        return m

    @classmethod
    def parse(cls, source: Source) -> Quote:
        state = cls()
        with source.under_state(state):
            state.children = source.parser.parse_source(source)
        return state


class List(BlockElement):
    """List block element"""

    priority = 6
    _prefix = ""
    pattern = re.compile(r" {,3}(\d{1,9}[.)]|[*\-+])(?:[ \t\n]|$)")

    class ParseInfo(NamedTuple):
        bullet: str
        ordered: bool
        start: int

    def __init__(self, info: List.ParseInfo) -> None:
        self.bullet, self.ordered, self.start = info
        self.tight = True

    @classmethod
    def match(cls, source: Source) -> bool:
        m = source.expect_re(cls.pattern)
        if not m:
            return False
        bullet, ordered, start = m.group(1), False, 1
        if bullet[:-1].isdigit():
            ordered = True
            start = int(bullet[:-1])
        source.context.list_info = cls.ParseInfo(bullet, ordered, start)
        return m is not None

    @classmethod
    def parse(cls, source: Source) -> List:
        state = cls(source.context.list_info)
        children = []
        tight = True
        has_blank_line = False
        parser = source.parser
        with source.under_state(state):
            while not source.exhausted:
                item_start = source._current_pos
                if parser.block_elements["ListItem"].match(source):
                    el = parser.block_elements["ListItem"].parse(source)
                    if not isinstance(el, BlockElement):
                        el = cast("type[ListItem]", parser.block_elements["ListItem"])(
                            el
                        )
                    el.source_span = (item_start, source.pos)
                    children.append(el)
                    source.anchor()
                    if has_blank_line:
                        tight = False
                elif BlankLine.match(source):
                    BlankLine.parse(source)
                    has_blank_line = True
                else:
                    source.reset()
                    break
        tight = tight and not any(
            isinstance(e, BlankLine) for item in children for e in item.children
        )
        if tight:
            for item in children:
                item._tight = tight
                for child in item.children:
                    if isinstance(child, Paragraph):
                        child._tight = tight
        state.children = children
        state.tight = tight
        return state


class ListItem(BlockElement):
    """List item element. It can only be created by List.parse"""

    virtual = True
    _tight = False
    pattern = re.compile(r" {,3}(\d{1,9}[.)]|[*\-+])(?:[ \t\n]|$)")

    class ParseInfo(NamedTuple):
        indent: int
        bullet: str
        mid: int

    def __init__(self, info: ListItem.ParseInfo) -> None:
        indent, bullet, mid = info
        self._prefix = " " * indent + re.escape(bullet) + " " * mid
        self._second_prefix = " " * (len(bullet) + indent + (mid or 1))

    @classmethod
    def parse_leading(cls, line: str, prefix_pos: int) -> tuple[int, str, int, str]:
        stripped_line = line[prefix_pos:].expandtabs(4).lstrip()
        indent = len(line) - prefix_pos - len(stripped_line)
        bullet, spaces, tail = partition_by_spaces(stripped_line)
        mid = len(spaces)
        if mid > 4:
            mid = 1
        return indent, bullet, mid, tail

    @classmethod
    def match(cls, source: Source) -> bool:
        if source.parser.block_elements["ThematicBreak"].match(source):
            return False
        if not source.expect_re(cls.pattern):
            return False
        next_line = source.next_line(False).expandtabs(4)
        prefix_pos = 0
        m = compile_prefix(source.prefix).match(next_line)
        if m is not None:
            prefix_pos = m.end()
        indent, bullet, mid, _ = cls.parse_leading(next_line.rstrip(), prefix_pos)
        parent = source.state
        assert isinstance(parent, List)
        if (
            parent.ordered
            and not bullet[:-1].isdigit()
            or bullet[-1] != parent.bullet[-1]
        ):
            return False
        if not parent.ordered and bullet != parent.bullet:
            return False
        source.context.list_item_info = cls.ParseInfo(indent, bullet, mid)
        return True

    @classmethod
    def parse(cls, source: Source) -> ListItem:
        state = cls(source.context.list_item_info)
        state.children = []
        with source.under_state(state):
            if _is_blank_line(source.next_line()):
                source.consume()
                if not source.next_line() or _is_blank_line(source.next_line()):
                    return state
            state.children = source.parser.parse_source(source)
        if isinstance(state.children[-1], BlankLine):
            # Remove the last blank line from list item
            blankline = cast(BlankLine, state.children.pop())
            if state.children:
                source.pos = blankline._anchor
        return state


class LinkRefDef(BlockElement):
    """Link reference definition:
    [label]: destination "title"
    """

    pattern = re.compile(r" {,3}(\[)", flags=re.MULTILINE)

    class ParseInfo(NamedTuple):
        link_label: inline_parser.Group
        link_dest: inline_parser.Group
        link_title: inline_parser.Group
        end: int

    def __init__(self, label: str, text: str, title: str | None = None) -> None:
        self.label = label
        self.dest = text
        self.title = title

    @classmethod
    def match(cls, source: Source) -> bool:
        m = source.expect_re(cls.pattern)
        if not m:
            return False
        text = source._buffer
        link_label = inline_parser._parse_link_label(text, m.start(1))
        if not link_label:  # no ending bracket
            return False
        if link_label.end >= len(text) or text[link_label.end] != ":":
            # no colon after the ending bracket
            return False
        i = inline_parser._parse_link_separator(text, link_label.end + 1)
        newline = text.find("\n", link_label.end + 1, i)
        if newline >= 0 and (
            cls._breaks_paragraph_at(source, newline + 1)
            or Paragraph.is_setext_heading(text[newline + 1 :].split("\n", 1)[0])
        ):
            # The destination is on the next line, which is not a continuation of
            # the paragraph that the definition is in
            return False
        try:
            link_dest, link_title = inline_parser._parse_link_dest_title(text, i)
        except inline_parser.ParseError:
            return False
        i = max(link_dest.end, link_title.end)
        end = find_next(text, "\n", i)
        if end >= 0:
            end += 1
        else:
            end = len(text)
        if text[i:end].strip():
            if link_title.text and "\n" in text[link_dest.end : link_title.start]:
                link_title = inline_parser._EMPTY_GROUP
                end = find_next(text, "\n", link_dest.end) + 1
            else:
                # There is content after the link title
                return False
        source.context.linkref_info = cls.ParseInfo(
            link_label, link_dest, link_title, end
        )
        return True

    @staticmethod
    def _breaks_paragraph_at(source: Source, pos: int) -> bool:
        """Tell whether the line at pos starts a block that ends a paragraph."""
        states = [s for s in source._states if hasattr(s, "_second_prefix")]
        saved = (source.pos, source.match, [s._prefix for s in states])
        try:
            source.pos = pos
            source._update_prefix()
            return Paragraph.break_paragraph(source)
        finally:
            source.pos, source.match = saved[0], saved[1]
            for state, prefix in zip(states, saved[2]):
                state._prefix = prefix
            source._prefix_cache = None

    @classmethod
    def parse(cls, source: Source) -> LinkRefDef:
        label, dest, title, pos = source.context.linkref_info
        normalized_label = normalize_label(label.text[1:-1])
        link_ref_defs = source.root.link_ref_defs
        if normalized_label not in link_ref_defs:
            link_ref_defs[normalized_label] = (dest.text, title.text)
        source.pos = pos
        # The definition took the first line of a list item: the lines that come
        # next have the prefix of the following lines, as after consume()
        source._update_prefix()
        return cls(normalized_label, dest.text, title.text)
