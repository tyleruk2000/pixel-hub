"""A tiny, safe extraction language for owner-written mappings (docs/custom-sources.md).

    path | filter | filter(arg, ...)

* **Path**: dotted names and brackets into a JSON value: ``data.temp``,
  ``items[0].title``, ``["odd key"].value``, ``readings[-1]``. An empty path (or
  ``$``) is the whole value. A missing key or index gives *missing*, never an
  error.
* **Filters** are pure functions from a fixed list (below), applied left to right.
  Arguments are literals only: numbers, quoted strings, ``true``, ``false``,
  ``null``.

Nothing is evaluated: the parser here builds a list of lookups and calls into
a closed table of functions. Expressions, strings, paths, arguments and outputs
are all bounded, so a hostile expression costs microseconds.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, tzinfo
from functools import lru_cache
from typing import Final

from pydantic import JsonValue

MAX_EXPRESSION = 256
MAX_SEGMENTS = 16
MAX_FILTERS = 8
MAX_ARGS = 16
MAX_STRING = 64
MAX_OUTPUT = 256
MAX_JOIN_ITEMS = 32


class _Missing:
    """No value at the path (distinct from JSON ``null``)."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "MISSING"

    def __bool__(self) -> bool:
        return False


MISSING: Final = _Missing()
Result = JsonValue | _Missing
Literal_ = str | int | float | bool | None


class ExtractError(ValueError):
    """An invalid expression; ``position`` is the character offset of the problem."""

    def __init__(self, message: str, position: int) -> None:
        super().__init__(f"{message} (at character {position + 1})")
        self.position = position


# -- tokens --------------------------------------------------------------------------------

_TOKEN = re.compile(
    r"""
    (?P<space>\s+)
  | (?P<number>-?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?)
  | (?P<name>[A-Za-z_][A-Za-z0-9_-]*)
  | (?P<string>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
  | (?P<punct>[.\[\]|(),$])
    """,
    re.VERBOSE,
)
_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"', "'": "'"}


@dataclass(frozen=True, slots=True)
class _Token:
    kind: str
    text: str
    pos: int


def _tokens(source: str) -> list[_Token]:
    out: list[_Token] = []
    pos = 0
    while pos < len(source):
        match = _TOKEN.match(source, pos)
        if match is None:
            raise ExtractError(f"unexpected character {source[pos]!r}", pos)
        kind = match.lastgroup or ""
        if kind != "space":
            out.append(_Token(kind, match.group(), pos))
        pos = match.end()
    out.append(_Token("end", "", len(source)))
    return out


def _unquote(token: _Token) -> str:
    body = token.text[1:-1]
    out: list[str] = []
    i = 0
    while i < len(body):
        char = body[i]
        if char == "\\":
            i += 1
            escaped = body[i] if i < len(body) else ""
            if escaped not in _ESCAPES:
                raise ExtractError(f"unknown escape \\{escaped}", token.pos + i)
            char = _ESCAPES[escaped]
        out.append(char)
        i += 1
    text = "".join(out)
    if len(text) > MAX_STRING:
        raise ExtractError(f"strings are at most {MAX_STRING} characters", token.pos)
    return text


# -- filters -------------------------------------------------------------------------------


def _number(value: Result) -> float | None:
    if isinstance(value, bool) or value is None or isinstance(value, _Missing):
        return None
    if isinstance(value, int | float):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def _tidy(number: float) -> int | float:
    return int(number) if number.is_integer() and abs(number) < 2**53 else number


def _text(value: Result) -> str:
    if isinstance(value, _Missing) or value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return str(_tidy(value))
    if isinstance(value, int | str):
        return str(value)
    return ""


def _int_arg(args: Sequence[Literal_], index: int, default: int, lo: int, hi: int) -> int:
    value = args[index] if index < len(args) else default
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise ValueError(f"argument {index + 1} must be a whole number {lo}-{hi}")
    return value


def _num_arg(args: Sequence[Literal_], index: int, default: float) -> float:
    value = args[index] if index < len(args) else default
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"argument {index + 1} must be a number")
    return float(value)


def _str_arg(args: Sequence[Literal_], index: int, default: str | None = None) -> str:
    value = args[index] if index < len(args) else default
    if not isinstance(value, str):
        raise TypeError(f"argument {index + 1} must be a string")
    return value


def _f_round(value: Result, args: Sequence[Literal_], _tz: tzinfo | None) -> Result:
    number = _number(value)
    if number is None:
        return MISSING
    digits = _int_arg(args, 0, 0, 0, 6)
    rounded = round(number, digits)
    return _tidy(rounded) if digits == 0 else rounded


def _f_fixed(value: Result, args: Sequence[Literal_], _tz: tzinfo | None) -> Result:
    number = _number(value)
    if number is None:
        return MISSING
    return f"{number:.{_int_arg(args, 0, 1, 0, 6)}f}"


def _f_scale(value: Result, args: Sequence[Literal_], _tz: tzinfo | None) -> Result:
    number = _number(value)
    if number is None:
        return MISSING
    result = number * _num_arg(args, 0, 1.0) + _num_arg(args, 1, 0.0)
    return _tidy(result) if math.isfinite(result) else MISSING


def _f_number(value: Result, _args: Sequence[Literal_], _tz: tzinfo | None) -> Result:
    number = _number(value)
    return MISSING if number is None else _tidy(number)


def _f_abs(value: Result, _args: Sequence[Literal_], _tz: tzinfo | None) -> Result:
    number = _number(value)
    return MISSING if number is None else _tidy(abs(number))


def _f_unit(value: Result, args: Sequence[Literal_], _tz: tzinfo | None) -> Result:
    if isinstance(value, _Missing) or value is None:
        return MISSING
    return f"{_text(value)}{_str_arg(args, 0)}"


def _f_default(value: Result, args: Sequence[Literal_], _tz: tzinfo | None) -> Result:
    if isinstance(value, _Missing) or value is None or value == "":
        return args[0] if args else MISSING
    return value


def _f_map(value: Result, args: Sequence[Literal_], _tz: tzinfo | None) -> Result:
    """``map(from1, to1, from2, to2, ..., [otherwise])``: keys compare as text."""
    key = _text(value)
    for i in range(0, len(args) - 1, 2):
        if _text(args[i]) == key:
            return args[i + 1]
    if len(args) % 2 == 1:
        return args[-1]
    return value


_DATE_DIRECTIVES = frozenset("aAbBdHIjmMpSyYZz%")
"""strftime directives that behave the same on every platform."""


def check_date_pattern(pattern: str) -> None:
    for match in re.finditer(r"%(.?)", pattern):
        if match.group(1) not in _DATE_DIRECTIVES:
            raise ValueError(f"date patterns may use %{', %'.join(sorted(_DATE_DIRECTIVES))}")


def _f_date(value: Result, args: Sequence[Literal_], tz: tzinfo | None) -> Result:
    pattern = _str_arg(args, 0, "%H:%M")
    check_date_pattern(pattern)
    when: datetime | None = None
    number = None if isinstance(value, str) else _number(value)
    if number is not None:
        seconds = number / 1000 if number > 1e11 else number  # noqa: PLR2004 - ms epochs
        try:
            when = datetime.fromtimestamp(seconds, UTC)
        except (OverflowError, OSError, ValueError):
            return MISSING
    elif isinstance(value, str):
        try:
            when = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return MISSING
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
    if when is None:
        return MISSING
    local = when.astimezone(tz) if tz is not None else when
    return local.strftime(pattern)


def _f_upper(value: Result, _args: Sequence[Literal_], _tz: tzinfo | None) -> Result:
    return value.upper() if isinstance(value, str) else value


def _f_lower(value: Result, _args: Sequence[Literal_], _tz: tzinfo | None) -> Result:
    return value.lower() if isinstance(value, str) else value


def _f_truncate(value: Result, args: Sequence[Literal_], _tz: tzinfo | None) -> Result:
    if not isinstance(value, str):
        return value
    return value[: _int_arg(args, 0, 20, 1, MAX_OUTPUT)]


def _f_first(value: Result, _args: Sequence[Literal_], _tz: tzinfo | None) -> Result:
    return value[0] if isinstance(value, list) and value else MISSING


def _f_last(value: Result, _args: Sequence[Literal_], _tz: tzinfo | None) -> Result:
    return value[-1] if isinstance(value, list) and value else MISSING


def _f_len(value: Result, _args: Sequence[Literal_], _tz: tzinfo | None) -> Result:
    return len(value) if isinstance(value, list | dict | str) else MISSING


def _f_join(value: Result, args: Sequence[Literal_], _tz: tzinfo | None) -> Result:
    if not isinstance(value, list):
        return value
    separator = _str_arg(args, 0, ", ")
    return separator.join(_text(item) for item in value[:MAX_JOIN_ITEMS])


Filter = Callable[[Result, Sequence[Literal_], tzinfo | None], Result]

FILTERS: Final[Mapping[str, tuple[Filter, int, int, str]]] = {
    "round": (_f_round, 0, 1, "round(digits=0): round a number"),
    "fixed": (_f_fixed, 0, 1, "fixed(digits=1): a number as text with fixed decimals"),
    "scale": (_f_scale, 1, 2, "scale(factor, offset=0): value * factor + offset"),
    "number": (_f_number, 0, 0, "number: text such as '21.5' to a number"),
    "abs": (_f_abs, 0, 0, "abs: drop the sign"),
    "unit": (_f_unit, 1, 1, "unit('W'): append a unit"),
    "default": (_f_default, 1, 1, "default(x): x when the value is missing, null or empty"),
    "map": (_f_map, 2, MAX_ARGS, "map(from, to, ..., [otherwise]): replace known values"),
    "date": (_f_date, 0, 1, "date('%H:%M'): format an ISO-8601 time or a Unix timestamp"),
    "upper": (_f_upper, 0, 0, "upper: upper-case text"),
    "lower": (_f_lower, 0, 0, "lower: lower-case text"),
    "truncate": (_f_truncate, 1, 1, "truncate(n): the first n characters"),
    "first": (_f_first, 0, 0, "first: the first item of a list"),
    "last": (_f_last, 0, 0, "last: the last item of a list"),
    "len": (_f_len, 0, 0, "len: the length of a list, object or text"),
    "join": (_f_join, 0, 1, "join(', '): list items as one text"),
}


# -- parsing -------------------------------------------------------------------------------

Segment = str | int


@dataclass(frozen=True, slots=True)
class _Call:
    name: str
    args: tuple[Literal_, ...]


@dataclass(frozen=True, slots=True)
class Extractor:
    """A compiled expression. ``apply`` never raises for any JSON input."""

    source: str
    path: tuple[Segment, ...]
    filters: tuple[_Call, ...]

    def apply(
        self, value: JsonValue, *, tz: tzinfo | None = None, skip_path: bool = False
    ) -> Result:
        """Run the expression on ``value``. ``skip_path`` applies the filters only
        (simulated sources produce a bare number whatever the real shape is)."""
        current: Result = value if skip_path else _walk(value, self.path)
        for call in self.filters:
            function = FILTERS[call.name][0]
            try:
                current = function(current, call.args, tz)
            except (ValueError, TypeError, OverflowError):
                return MISSING
        if isinstance(current, str) and len(current) > MAX_OUTPUT:
            return current[:MAX_OUTPUT]
        return current


def _walk(value: JsonValue, path: Sequence[Segment]) -> Result:
    current: Result = value
    for segment in path:
        if isinstance(segment, int):
            if not isinstance(current, list) or not -len(current) <= segment < len(current):
                return MISSING
            current = current[segment]
        else:
            if not isinstance(current, dict) or segment not in current:
                return MISSING
            current = current[segment]
    return current


class _Parser:
    def __init__(self, source: str) -> None:
        self.source = source
        self.tokens = _tokens(source)
        self.i = 0

    @property
    def token(self) -> _Token:
        return self.tokens[self.i]

    def take(self, kind: str, text: str | None = None) -> _Token:
        token = self.token
        if token.kind != kind or (text is not None and token.text != text):
            wanted = repr(text) if text is not None else kind
            found = repr(token.text) if token.text else "the end"
            raise ExtractError(f"expected {wanted}, found {found}", token.pos)
        self.i += 1
        return token

    def at(self, text: str) -> bool:
        return self.token.kind == "punct" and self.token.text == text

    def parse(self) -> Extractor:
        path = self.path()
        filters: list[_Call] = []
        while self.at("|"):
            self.i += 1
            filters.append(self.call())
            if len(filters) > MAX_FILTERS:
                raise ExtractError(f"at most {MAX_FILTERS} filters", self.token.pos)
        if self.token.kind != "end":
            raise ExtractError(f"unexpected {self.token.text!r}", self.token.pos)
        return Extractor(self.source, tuple(path), tuple(filters))

    def path(self) -> list[Segment]:
        segments: list[Segment] = []
        if self.at("$"):
            self.i += 1
        elif self.token.kind == "name":
            segments.append(self.take("name").text)
        while self.at(".") or self.at("["):
            if self.at("."):
                self.i += 1
                segments.append(self.take("name").text)
            else:
                self.i += 1
                token = self.token
                if token.kind == "number" and re.fullmatch(r"-?\d+", token.text):
                    self.i += 1
                    index = int(token.text)
                    if abs(index) > 1_000_000:  # noqa: PLR2004
                        raise ExtractError("index out of range", token.pos)
                    segments.append(index)
                elif token.kind == "string":
                    self.i += 1
                    segments.append(_unquote(token))
                else:
                    raise ExtractError("expected a whole number or a quoted key", token.pos)
                self.take("punct", "]")
            if len(segments) > MAX_SEGMENTS:
                raise ExtractError(f"paths have at most {MAX_SEGMENTS} parts", self.token.pos)
        return segments

    def call(self) -> _Call:
        name_token = self.take("name")
        name = name_token.text
        if name not in FILTERS:
            known = ", ".join(sorted(FILTERS))
            raise ExtractError(f"unknown filter {name!r} (known: {known})", name_token.pos)
        args: list[Literal_] = []
        if self.at("("):
            self.i += 1
            while not self.at(")"):
                args.append(self.literal())
                if len(args) > MAX_ARGS:
                    raise ExtractError(f"at most {MAX_ARGS} arguments", self.token.pos)
                if not self.at(")"):
                    self.take("punct", ",")
            self.i += 1
        _, low, high, usage = FILTERS[name]
        if not low <= len(args) <= high:
            raise ExtractError(f"{usage}", name_token.pos)
        if name == "date" and args:
            try:
                check_date_pattern(_str_arg(args, 0))
            except ValueError as exc:
                raise ExtractError(str(exc), name_token.pos) from None
        return _Call(name, tuple(args))

    def literal(self) -> Literal_:
        token = self.token
        self.i += 1
        if token.kind == "string":
            return _unquote(token)
        if token.kind == "number":
            number = float(token.text)
            if not math.isfinite(number) or abs(number) > 1e15:  # noqa: PLR2004
                raise ExtractError("number out of range", token.pos)
            return int(token.text) if re.fullmatch(r"-?\d+", token.text) else number
        if token.kind == "name" and token.text in ("true", "false", "null"):
            return {"true": True, "false": False, "null": None}[token.text]
        raise ExtractError("expected a number, a quoted string, true, false or null", token.pos)


@lru_cache(maxsize=256)
def compile_expression(source: str) -> Extractor:
    """Parse ``source``; raises ``ExtractError`` with a position for anything invalid."""
    if len(source) > MAX_EXPRESSION:
        raise ExtractError(f"expressions are at most {MAX_EXPRESSION} characters", MAX_EXPRESSION)
    return _Parser(source).parse()


def check_expression(source: str) -> str:
    """For Pydantic validators: returns ``source`` or raises ``ValueError``."""
    compile_expression(source)
    return source


def extract(value: JsonValue, expression: str, *, tz: tzinfo | None = None) -> Result:
    """Compile (cached) and apply in one step."""
    return compile_expression(expression).apply(value, tz=tz)


def display_text(result: Result) -> str | None:
    """A result as text for a screen; None for missing or null (draw ``--``)."""
    if isinstance(result, _Missing) or result is None:
        return None
    if isinstance(result, list | dict):
        return None
    return _text(result)[:MAX_OUTPUT]


def numeric(result: Result) -> float | None:
    """A result as a finite number, if it is one (numbers, numeric text, booleans as 0/1)."""
    if isinstance(result, bool):
        return 1.0 if result else 0.0
    return _number(result)
