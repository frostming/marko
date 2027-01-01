"""
Extra elements
"""

from __future__ import annotations

import heapq
import itertools
import re
from typing import Any, cast

from marko import block, inline
from marko.element import _SourceMap
from marko.source import Source


class Paragraph(block.Paragraph):
    _task_list_item_pattern = re.compile(r"(\[[\sxX]\])\s+\S")
    override = True

    def _parse_task_marker(self) -> None:
        m = self._task_list_item_pattern.match(self.inline_body)
        if m:
            self.checked = m.group(1)[1:-1].lower() == "x"
            self.inline_body = self.inline_body[m.end(1) :]
            if self._inline_positions is not None:
                self._inline_positions = self._inline_positions[m.end(1) :]


class ListItem(block.ListItem):
    override = True

    @classmethod
    def parse(cls, source: Source) -> block.ListItem:
        item = super().parse(source)
        if item.children and isinstance(item.children[0], Paragraph):
            item.children[0]._parse_task_marker()
        return item


class Strikethrough(inline.InlineElement):
    pattern = re.compile(r"(?<!~)(~|~~)([^~]+)\1(?!~)")
    priority = 5
    parse_children = True
    parse_group = 2


class _MatchObj:
    def __init__(self, match, start_shift=0, end_shift=0):
        self._match = match
        self._start_shift = start_shift
        self._end_shift = end_shift

    def start(self, n=0):
        start = self._match.start() + self._start_shift
        if n == 0:
            return start
        return max(start, self._match.start(n))

    def end(self, n=0):
        end = self._match.end() + self._end_shift
        if n == 0:
            return end
        return min(end, self._match.end(n))

    def group(self, n=0):
        start = max(self.start(n) - self._match.start(n), 0) or None
        end = min(self.end(n) - self._match.end(n), 0) or None
        return self._match.group(n)[start:end]

    def __getattr__(self, name):
        return getattr(self._match, name)


class Url(inline.AutoLink):
    www_pattern = re.compile(
        r"(?:^|(?<=[\s*_~(\uff00-\uffef]))(www\.([\w.\-]*?\.[\w.\-]+)[^<\s]*)"
    )
    bare_pattern = re.compile(
        r"(?:^|(?<=[\s*_~(\uff00-\uffef]))((?:https?|ftp)://([\w.\-]*?\.[\w.\-]+)"
        r"[^<\s]*)"
    )
    # The domain is everything up to its first dot, then the longest run that
    # ends with a letter or digit, so a failed match only rescans it once.
    email_pattern = r"[\w.\-+]+@[\w\-]*\.[\w.\-]*[a-zA-Z0-9]"
    _email = re.compile(r"(%s)(?=[\s.<]|\Z)" % email_pattern)
    # A run of local part characters ending with an @, matched from its start.
    _email_local = re.compile(r"(?<![\w.\-+])[\w.\-+]*@")
    # A character after which an autolink may start.
    _start_char = re.compile(r"[\s*_~(\uff00-\uffef]")
    priority = 5

    def __init__(self, match):
        super().__init__(match)
        if self.www_pattern.match(self.dest):
            self.dest = "http://" + self.dest

    def _syntax_spans(self, match):
        return None

    @classmethod
    def _find_emails(cls, text, urls):
        """Find the email autolinks outside of the URL matches ``urls``.

        An email may start at the beginning of the text or after a character in
        ``_start_char``, which includes ``_``, a local part character. Trying it
        from every such position would scan the same local part and domain again
        and again, so each local part is tried only once, from its first
        position where a link can start.
        """
        last_end = 0
        urls = iter(urls)
        url = next(urls, None)
        for local in cls._email_local.finditer(text):
            at = local.end() - 1
            while url is not None and url.end() <= at:
                url = next(urls, None)
            if url is not None and url.start() <= at:
                continue
            start = max(local.start(), last_end)
            if start > 0 and not cls._start_char.match(text, start - 1):
                m = cls._start_char.search(text, start, at)
                if m is None:
                    continue
                start = m.end()
            match = cls._email.match(text, start)
            if match:
                last_end = match.end()
                yield match

    @classmethod
    def _find_bare(cls, text):
        urls = list(cls.bare_pattern.finditer(text))
        return heapq.merge(urls, cls._find_emails(text, urls), key=lambda m: m.start())

    @classmethod
    def find(cls, text, *, source):
        for match in itertools.chain(
            cls.www_pattern.finditer(text), cls._find_bare(text)
        ):
            domain = match.group(2) if match.re.groups > 1 else None
            if domain:
                parts = domain.split(".")
                if len(parts) < 2 or any("_" in p for p in parts[-2:]):
                    continue
            link_text = match.group()
            if link_text[-1] in ("?", "!", ".", ",", ":", "*", "_", "~"):
                match = _MatchObj(match, end_shift=-1)
            elif link_text[-1] == ")" and link_text.count(")") > link_text.count("("):
                shift = link_text.count(")") - link_text.count("(")
                match = _MatchObj(match, end_shift=-shift)
            else:
                m = re.search(r"&[a-zA-Z]+;$", link_text)
                if m:
                    match = _MatchObj(match, end_shift=-len(m.group()))
            yield match


class Table(block.BlockElement):
    """A table element."""

    _prefix = ""
    #: The most empty cells a document may get by padding short table rows to
    #: the header's width, the same limit as cmark-gfm. A short row past it ends
    #: the table, so that a wide header and many one-cell rows can't blow up
    #: the output.
    MAX_AUTOCOMPLETED_CELLS = 0x80000

    def __init__(self, children: list[TableRow], delimiters: list[str]) -> None:
        self.children = children
        self.delimiters = delimiters

    @property
    def head(self) -> TableRow:
        return cast(TableRow, self.children[0])

    @property
    def num_of_cols(self) -> int:
        return len(self.head.children)

    @classmethod
    def match(cls, source):
        table_start = source._current_pos
        source.anchor()
        if not TableRow.match(source) or source.context.is_delimiter:
            return False
        head_span = source.context.row_span
        if TableRow.pipe.search(source.next_line()) is None:
            return False
        # consume the first row, we don't use source.consume() here
        # because that may unexpectedly update the line prefix.
        source.pos = source.match.end()
        head = TableRow(
            [
                TableCell(cell, start)
                for cell, start in zip(source.context.cells, source.context.cell_starts)
            ]
        )
        head.source_span = head_span
        if (
            not TableRow.match(source)
            or not source.context.is_delimiter
            or len(source.context.cells) != len(head.children)
        ):
            source.reset()  # invalid table, revert the source position
            return False
        source.context.table_info = {
            "children": [head],
            "delimiters": source.context.cells,
        }
        source.context.table_start = table_start
        source.consume()  # consume the second row
        return True

    @classmethod
    def parse(cls, source):
        rv = cls(**source.context.table_info)
        table_start = source.context.table_start
        with source.under_state(rv):
            for d, th in zip(rv.delimiters, rv.head.children):
                stripped_d = d.strip()
                th.header = True
                if stripped_d[0] == ":" and stripped_d[-1] == ":":
                    th.align = "center"
                elif stripped_d[0] == ":":
                    th.align = "left"
                elif stripped_d[-1] == ":":
                    th.align = "right"
            while not source.exhausted:
                for e in source.parser._build_block_element_list():
                    if issubclass(e, (Table, block.Paragraph)):
                        continue
                    if e.match(source):
                        break
                else:
                    if TableRow.match(source):
                        padded = getattr(source.context, "autocompleted_cells", 0)
                        padded += max(rv.num_of_cols - len(source.context.cells), 0)
                        if padded > cls.MAX_AUTOCOMPLETED_CELLS:
                            break
                        source.context.autocompleted_cells = padded
                        rv.children.append(TableRow.parse(source))
                        continue
                break
        rv.source_span = (table_start, source.pos)
        return rv


class TableRow(block.BlockElement):
    """A table row element."""

    splitter = re.compile(r"\s*(?<!\\)\|\s*")
    pipe = re.compile(r"(?<!\\)\|")
    delimiter = re.compile(r":?-+:?")
    virtual = True

    def __init__(self, cells: list[TableCell]) -> None:
        self.children = cells

    @classmethod
    def match(cls, source: Source) -> Any:
        line = source.next_line()
        if not line or not re.match(r" {,3}\S", line):
            return False
        line_start = source.match.start() if source.match else source.pos
        source.context.row_span = (line_start, line_start + len(line))
        stripped = line.strip()
        leading = len(line) - len(line.lstrip())
        parts = []
        starts = []
        last = 0
        # Same as splitting by `splitter`, which takes quadratic time on a long
        # whitespace run: find the pipes, then strip the whitespace around them.
        for m in cls.pipe.finditer(stripped):
            parts.append(stripped[last : m.start()].rstrip())
            starts.append(line_start + leading + last)
            last = m.end()
            while last < len(stripped) and stripped[last].isspace():
                last += 1
        parts.append(stripped[last:])
        starts.append(line_start + leading + last)
        if parts and not parts[0]:
            parts.pop(0)
            starts.pop(0)
        if parts and not parts[-1]:
            parts.pop()
            starts.pop()
        if len(parts) < 1:
            return False
        source.context.cells = parts
        source.context.cell_starts = starts
        source.context.is_delimiter = all(cls.delimiter.match(cell) for cell in parts)
        return True

    @classmethod
    def parse(cls, source: Source) -> TableRow:
        source.consume()
        parent = cast(Table, source.state)
        cells: list[str] = source.context.cells[:]
        starts: list[int | None] = source.context.cell_starts[:]
        if len(cells) < parent.num_of_cols:
            pad = parent.num_of_cols - len(cells)
            cells.extend("" for _ in range(pad))
            starts.extend(None for _ in range(pad))
        elif len(cells) > parent.num_of_cols:
            cells = cells[: parent.num_of_cols]
            starts = starts[: parent.num_of_cols]
        cell_elements = [TableCell(cell, start) for cell, start in zip(cells, starts)]
        for head, cell in zip(parent.head.children, cell_elements):
            cell.align = cast(TableCell, head).align
        rv = cls(cell_elements)
        rv.source_span = source.context.row_span
        return rv


class TableCell(block.BlockElement):
    """A table cell element."""

    virtual = True

    def __init__(self, text: str, position: int | None = None) -> None:
        stripped = text.strip()
        self.inline_body = stripped.replace("\\|", "|")
        self.header = False
        self.align: str | None = None
        if position is not None:
            self.source_span = (position, position + len(text))
            pos = position + (len(text) - len(text.lstrip()))
            self._inline_positions = _SourceMap.from_positions(
                pos + i
                for i in range(len(stripped))
                if not (
                    stripped[i] == "\\"
                    and i + 1 < len(stripped)
                    and stripped[i + 1] == "|"
                )
            )


class Alert(block.Quote):
    """Alert block element: block quote with a header like WARNING, NOTE, TIP, IMPORTANT, or CAUTION."""

    priority = block.Quote.priority + 1

    @classmethod
    def match(cls, source):
        return source.expect_re(
            r"(?im) {,3}>\s*\[\!(WARNING|NOTE|TIP|IMPORTANT|CAUTION)\]\s*$"
        )

    @classmethod
    def parse(cls, source):
        alert_type = source.match.group(1).upper()
        source.next_line(require_prefix=False)
        source.consume()
        state = cls(alert_type)
        with source.under_state(state):
            state.children = source.parser.parse_source(source)
        return state

    def __init__(self, alert_type):
        self.alert_type = alert_type
