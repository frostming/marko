"""
Helper functions and data structures
"""

from __future__ import annotations

import bisect
import dataclasses
import re
from functools import lru_cache, partial
from importlib import import_module
from typing import TYPE_CHECKING, Callable, Generic, TypeVar, cast, overload

from marko.renderer import Renderer

if TYPE_CHECKING:
    from collections.abc import Container, Iterable
    from typing import Any

    from marko.element import Element


T = TypeVar("T")
U = TypeVar("U")
ElementT = TypeVar("ElementT", bound="Element")
RendererFunc = Callable[[T, ElementT], U]


@lru_cache(maxsize=None)
def camel_to_snake_case(name: str) -> str:
    """Takes a camelCased string and converts to snake_case."""
    pattern = r"[A-Z][a-z]+|[A-Z]+(?![a-z])"
    return "_".join(map(str.lower, re.findall(pattern, name)))


def is_paired(text: Iterable[str], open: str = "(", close: str = ")") -> bool:
    """Check if the text only contains:
    1. blackslash escaped parentheses, or
    2. parentheses paired.
    """
    count = 0
    escape = False
    for c in text:
        if escape:
            escape = False
        elif c == "\\":
            escape = True
        elif c == open:
            count += 1
        elif c == close:
            if count == 0:
                return False
            count -= 1
    return count == 0


def normalize_label(label: str) -> str:
    """Return the normalized form of link label."""
    return re.sub(r"\s+", " ", label).strip().casefold()


def find_next(
    text: str,
    target: Container[str],
    start: int = 0,
    end: int | None = None,
    disallowed: Container[str] = (),
) -> int:
    """Find the next occurrence of target in text, and return the index
    Characters are escaped by backslash.
    Optional disallowed characters can be specified, if found, the search
    will fail with -2 returned. Otherwise, -1 is returned if not found.
    """
    if end is None:
        end = len(text)
    i = start
    escaped = False
    while i < end:
        c = text[i]
        if escaped:
            escaped = False
        elif c in target:
            return i
        elif c in disallowed:
            return -2
        elif c == "\\":
            escaped = True
        i += 1
    return -1


def partition_by_spaces(text: str, spaces: str = " \t") -> tuple[str, str, str]:
    """Split the given text by spaces or tabs, and return a tuple of
    (start, delimiter, remaining). If spaces are not found, the latter
    two elements will be empty.
    """
    start = end = -1
    for i, c in enumerate(text):
        if c in spaces:
            if start >= 0:
                continue
            start = i
        elif start >= 0:
            end = i
            break
    if start < 0:
        return text, "", ""
    if end < 0:
        return text[:start], text[start:], ""
    return text[:start], text[start:end], text[end:]


@lru_cache(maxsize=16)
def _expanded_lengths(line: str) -> list[int]:
    """The length of ``line[:i + 1].expandtabs(4)`` for each ``i``."""
    lengths = []
    length = col = 0
    for c in line:
        width = 4 - col % 4 if c == "\t" else 1
        length += width
        col = 0 if c in "\r\n" else col + width
        lengths.append(length)
    return lengths


def raw_index_of_column(line: str, column: int) -> tuple[int, int]:
    """Find where ``column`` of ``line.expandtabs(4)`` falls in ``line``.

    Return ``(i, d)`` for the smallest ``i`` such that ``line[:i].expandtabs(4)``
    is at least ``column`` long, where ``d`` is how much longer it is (the part of
    a tab beyond the column), or ``(-1, 0)`` if the whole line is shorter.
    Expanding every slice of the line instead costs quadratic time on long lines,
    and nested blocks ask this for the same line once per level.
    """
    if column <= 0:
        return (1, len(line[:1].expandtabs(4)) - column) if line else (-1, 0)
    if "\t" not in line:
        return (column, 0) if column <= len(line) else (-1, 0)
    lengths = _expanded_lengths(line)
    i = bisect.bisect_left(lengths, column)
    if i == len(lengths):
        return -1, 0
    return i + 1, lengths[i] - column


_SPACE_QUANTIFIER = re.compile(r"\{(\d*)(,?)(\d*)\}")


@lru_cache(maxsize=1024)
def compile_prefix(prefix: str) -> re.Pattern[str]:
    """Compile a line prefix made by joining the prefixes of nested blocks.

    Every run of adjacent space atoms, such as ``" {1,4}"``, ``" "`` or ``"\\ "``,
    is merged into one greedy quantifier with the summed bounds. Greedy
    backtracking over such a run settles on the longest total that lets the rest
    of the prefix match, which is exactly what the merged quantifier does, so the
    match ends at the same place. Without the merge, a line that fails to match
    retries every way of splitting the spaces between the nested blocks, which
    grows exponentially with the nesting depth.
    """
    out: list[str] = []
    run: list[str] = []
    low = 0
    high: int | None = 0

    def flush() -> None:
        nonlocal low, high
        if len(run) == 1:
            out.append(run[0])
        elif run:
            out.append(f" {{{low},{'' if high is None else high}}}")
        run.clear()
        low = high = 0

    i, n = 0, len(prefix)
    while i < n:
        c = prefix[i]
        if c == " " or prefix.startswith("\\ ", i):
            j = i + (1 if c == " " else 2)
            a: int = 1
            b: int | None = 1
            m = _SPACE_QUANTIFIER.match(prefix, j)
            if m and (m.group(1) or m.group(3)):
                if m.group(2):
                    a = int(m.group(1) or 0)
                    b = int(m.group(3)) if m.group(3) else None
                    j = m.end()
                elif not m.group(3):
                    a = b = int(m.group(1))
                    j = m.end()
            if j < n and prefix[j] in "*+?{":
                # Some other quantifier, leave it as written.
                flush()
                out.append(prefix[i:j])
                i = j
                continue
            run.append(prefix[i:j])
            low += a
            high = None if high is None or b is None else high + b
            i = j
            continue
        flush()
        if c == "\\":
            out.append(prefix[i : i + 2])
            i += 2
        elif c == "[":
            j = i + 1
            if prefix.startswith("^", j):
                j += 1
            if prefix.startswith("]", j):
                j += 1
            while j < n and prefix[j] != "]":
                j += 2 if prefix[j] == "\\" else 1
            out.append(prefix[i : j + 1])
            i = j + 1
        else:
            out.append(c)
            i += 1
    flush()
    return re.compile("".join(out))


@dataclasses.dataclass(frozen=True)
class MarkoExtension:
    parser_mixins: list[type] = dataclasses.field(default_factory=list)
    renderer_mixins: list[type] = dataclasses.field(default_factory=list)
    elements: list[type[Element]] = dataclasses.field(default_factory=list)


def load_extension(name: str, **kwargs: Any) -> MarkoExtension:
    """Load extension object from a string.
    First try `marko.ext.<name>` if possible
    """
    module = None
    if "." not in name:
        try:
            module = import_module(f"marko.ext.{name}")
        except ImportError:
            pass
    if module is None:
        try:
            module = import_module(name)
        except ImportError as e:
            raise ImportError(f"Extension {name} cannot be imported") from e

    try:
        return module.make_extension(**kwargs)
    except AttributeError:
        raise AttributeError(
            f"Module {name} does not have 'make_extension' attributte."
        ) from None


class _RendererDispatcher(Generic[T, ElementT, U]):
    name: str

    def __init__(
        self,
        types: type[Renderer] | tuple[type[Renderer], ...],
        func: RendererFunc[T, ElementT, U],
    ) -> None:
        from marko.ast_renderer import ASTRenderer, XMLRenderer

        self._mapping = {types: func}
        self._mapping.setdefault((ASTRenderer, XMLRenderer), self.render_ast)

    def dispatch(
        self: _RendererDispatcher[T, ElementT, U],
        types: type[Renderer] | tuple[type[Renderer], ...],
    ) -> Callable[[RendererFunc[T, ElementT, U]], _RendererDispatcher[T, ElementT, U]]:
        def decorator(
            func: RendererFunc[T, ElementT, U],
        ) -> _RendererDispatcher[T, ElementT, U]:
            self._mapping[types] = func
            return self

        return decorator

    def __set_name__(self, owner: type, name: str) -> None:
        self.name = name

    @staticmethod
    def render_ast(self, element: Element) -> Any:
        return self.render_children(element)

    def super_render(self, r: Any, element: Element) -> Any:
        """Call on the next class in the MRO which has the same method."""
        klasses = (c for c in type(r).mro() if self.name in c.__dict__)
        try:
            next(klasses)  # skip the current class
            parent = next(klasses)
        except StopIteration:
            raise NotImplementedError(f"Unsupported renderer {type(r)}") from None
        else:
            return getattr(parent, self.name)(r, element)

    @overload
    def __get__(
        self: _RendererDispatcher[T, ElementT, U],
        obj: None,
        owner: type,
    ) -> _RendererDispatcher[T, ElementT, U]: ...

    @overload
    def __get__(
        self: _RendererDispatcher[T, ElementT, U],
        obj: Renderer,
        owner: type,
    ) -> RendererFunc[T, ElementT, U]: ...

    def __get__(
        self: _RendererDispatcher[T, ElementT, U],
        obj: Renderer | None,
        owner: type,
    ) -> RendererFunc[T, ElementT, U] | _RendererDispatcher[T, ElementT, U]:
        if obj is None:
            return self
        for types, func in self._mapping.items():
            if isinstance(obj, types):
                return partial(func, cast(T, obj))
        return partial(self.super_render, obj)


def render_dispatch(
    types: type[Renderer] | tuple[type[Renderer], ...],
) -> Callable[[RendererFunc[T, ElementT, U]], _RendererDispatcher[T, ElementT, U]]:
    def decorator(
        func: RendererFunc[T, ElementT, U],
    ) -> _RendererDispatcher[T, ElementT, U]:
        return _RendererDispatcher(types, func)

    return decorator
