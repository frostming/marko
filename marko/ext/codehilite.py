r"""
Code highlight extension
~~~~~~~~~~~~~~~~~~~~~~~~

Enable code highlight using ``pygments``. This requires to install `codehilite` extras::

    pip install marko[codehilite]

Arguments:
    All arguments are passed to ``pygments.formatters.html.HtmlFormatter``.

Options can also be given per code block in the info string of a fenced code
block, as comma-separated ``key=value`` pairs whose values are JSON. Since the
info string is written by the document author, only these options are accepted
there: ``filename``, ``hl_lines``, ``linenos``, ``linenostart``, ``linenostep``,
``linenospecial`` and ``wrapcode``. Other keys and invalid values are ignored.

Usage::

    from marko import Markdown

    markdown = Markdown(extensions=['codehilite'])
    markdown.convert('```python filename="my_script.py"\nprint('hello world')\n```')
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from pygments import highlight
from pygments.formatters import html
from pygments.lexers import get_lexer_by_name, guess_lexer
from pygments.util import ClassNotFound

from marko import HTMLRenderer
from marko.helpers import MarkoExtension, render_dispatch

if TYPE_CHECKING:
    from typing import Any, Callable


_MAX_INT_OPTION = 10**9


def _is_int(value: Any, minimum: int) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and minimum <= value <= _MAX_INT_OPTION
    )


def _is_filename(value: Any) -> bool:
    return isinstance(value, str) and not any(c in value for c in "<>&\"'")


def _is_hl_lines(value: Any) -> bool:
    if isinstance(value, str):
        value = value.split()
        if not all(v.isascii() and v.isdigit() and len(v) < 10 for v in value):
            return False
        value = [int(v) for v in value]
    return isinstance(value, list) and all(_is_int(v, 0) for v in value)


# Options that a document may set in the info string of a fenced code block,
# with a check of the value. Other formatter options can read or write files
# (``cssfile``, ``tagsfile``) or emit raw HTML (``title``, ``prestyles``, ...),
# so they are left to the application.
_ALLOWED_EXTRAS: dict[str, Callable[[Any], bool]] = {
    "filename": _is_filename,
    "hl_lines": _is_hl_lines,
    "linenos": lambda v: isinstance(v, bool) or v in ("table", "inline"),
    "linenostart": lambda v: _is_int(v, 0),
    "linenostep": lambda v: _is_int(v, 1),
    "linenospecial": lambda v: _is_int(v, 0),
    "wrapcode": lambda v: isinstance(v, bool),
}


def _parse_extras(line: str | None) -> dict[str, Any]:
    if not line:
        return {}
    extras = {}
    for token in line.split(","):
        k, has_eq, v = token.partition("=")
        k = k.strip()
        if not has_eq or k not in _ALLOWED_EXTRAS:
            continue
        try:
            parsed_v = json.loads(v)
        except (ValueError, RecursionError):
            continue
        if _ALLOWED_EXTRAS[k](parsed_v):
            extras[k] = parsed_v
    return extras


class CodeHiliteRendererMixin:
    options: dict[str, Any] = {}

    @render_dispatch(HTMLRenderer)
    def render_fenced_code(self, element):
        code = element.children[0].children
        options = {**self.options, **_parse_extras(getattr(element, "extra", None))}
        if element.lang:
            try:
                lexer = get_lexer_by_name(element.lang, stripall=True)
            except ClassNotFound:
                lexer = guess_lexer(code)
        else:
            lexer = guess_lexer(code)
        formatter = html.HtmlFormatter(**options)
        return highlight(code, lexer, formatter)


def make_extension(**options):
    mixin_cls = type(
        "CodeHiliteRendererMixin", (CodeHiliteRendererMixin,), {"options": options}
    )
    return MarkoExtension(renderer_mixins=[mixin_cls])
