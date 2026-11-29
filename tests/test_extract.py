"""The extraction language: paths, filters, errors with positions, limits, a little fuzz."""

from __future__ import annotations

import random
import re
import string
from datetime import UTC
from zoneinfo import ZoneInfo

import pytest
from pydantic import JsonValue

from pixelhub.sdk.extract import (
    FILTERS,
    MAX_EXPRESSION,
    MAX_FILTERS,
    MAX_OUTPUT,
    MAX_SEGMENTS,
    MISSING,
    ExtractError,
    compile_expression,
    display_text,
    extract,
    numeric,
)

DOC: JsonValue = {
    "data": {"temp": "21.456", "list": [1, 2, 3], "on": True, "none": None},
    "odd key": {"v": 5},
    "ts": "2026-11-29T12:00:00Z",
    "epoch": 1764417600,
    "epoch_ms": 1764417600000,
    "items": [{"title": "One"}, {"title": "Two"}],
}


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("", DOC),
        ("$", DOC),
        ("data.temp", "21.456"),
        ("data.temp | number", 21.456),
        ("data.temp | number | round(1)", 21.5),
        ("data.temp | round", 21),
        ("data.temp | fixed(2)", "21.46"),
        ("data.list[0]", 1),
        ("data.list[-1]", 3),
        ("data.list[3]", MISSING),
        ('["odd key"].v', 5),
        ("['odd key'].v | scale(2, 1)", 11),
        ("data.temp | scale(0.001) | round(3)", 0.021),
        ("data.on | map(true, 'ON', 'OFF')", "ON"),
        ("data.list[1] | map(1, 'one', 2, 'two')", "two"),
        ("data.list[2] | map(1, 'one')", 3),
        ("data.none | default('--')", "--"),
        ("missing.path | default(0)", 0),
        ("missing.path", MISSING),
        ("data.temp | unit(' C')", "21.456 C"),
        ("ts | date('%H:%M')", "12:00"),
        ("epoch | date('%Y-%m-%d %H:%M')", "2025-11-29 12:00"),
        ("epoch_ms | date('%H:%M')", "12:00"),
        ("ts | date", "12:00"),
        ("items[0].title | upper", "ONE"),
        ("items | len", 2),
        ("items | last", {"title": "Two"}),
        ("data.list | join('/')", "1/2/3"),
        ("data.temp | truncate(4)", "21.4"),
        ("data.list[0] | abs", 1),
        ("data.temp | upper | lower", "21.456"),
        ("data.list | first | scale(-2) | abs", 2),
    ],
)
def test_expressions(expression: str, expected: object) -> None:
    assert extract(DOC, expression) == expected


def test_date_follows_the_time_zone() -> None:
    london = compile_expression("ts | date('%H:%M %Z')").apply(DOC, tz=ZoneInfo("Europe/Paris"))
    assert london == "13:00 CET"
    assert compile_expression("ts | date('%H:%M')").apply(DOC, tz=UTC) == "12:00"


def test_filters_on_the_wrong_type_give_missing_not_errors() -> None:
    assert extract(DOC, "data | round") is MISSING
    assert extract(DOC, "data.temp | round('x')") is MISSING
    assert extract(DOC, "ts | number") is MISSING
    assert extract({"n": 1e308}, "n | scale(10)") is MISSING
    assert extract({"s": "nope"}, "s | date") is MISSING
    assert extract(None, "a.b") is MISSING
    assert extract([1], "a") is MISSING


@pytest.mark.parametrize(
    ("expression", "message", "position"),
    [
        ("data.", "expected name", 5),
        ("data | nope", "unknown filter 'nope'", 7),
        ("data[1.5]", "whole number or a quoted key", 5),
        ("data[x]", "whole number or a quoted key", 5),
        ("data | round(1", "expected ','", 14),
        ("data | scale", "scale(factor, offset=0)", 7),
        ("data | round(1, 2)", "round(digits=0)", 7),
        ("data | date('%-d')", "date patterns may use", 7),
        ("__import__('os')", "unexpected '('", 10),
        ("data | round(x)", "expected a number, a quoted string", 13),
        ("a ; b", "unexpected character ';'", 2),
        ("'unterminated", "unexpected character", 0),
        ("data | unit('\\q')", "unknown escape", 13),
        ("data | round(1e400)", "number out of range", 13),
    ],
)
def test_errors_carry_positions(expression: str, message: str, position: int) -> None:
    with pytest.raises(ExtractError, match=re.escape(message)) as caught:
        compile_expression(expression)
    assert caught.value.position == position


def test_limits() -> None:
    with pytest.raises(ExtractError, match="at most 256"):
        compile_expression("a" * (MAX_EXPRESSION + 1))
    with pytest.raises(ExtractError, match="at most 16 parts"):
        compile_expression(".".join(["a"] * (MAX_SEGMENTS + 1)))
    with pytest.raises(ExtractError, match="at most 8 filters"):
        compile_expression("a" + " | abs" * (MAX_FILTERS + 1))
    with pytest.raises(ExtractError, match="strings are at most 64"):
        compile_expression(f"a | unit('{'x' * 65}')")
    with pytest.raises(ExtractError, match="index out of range"):
        compile_expression("a[10000000]")
    long: JsonValue = {"s": "x" * 5000}
    result = extract(long, "s")
    assert isinstance(result, str)
    assert len(result) == MAX_OUTPUT


def test_display_and_numeric_helpers() -> None:
    assert display_text(MISSING) is None
    assert display_text(None) is None
    assert display_text({"a": 1}) is None
    assert display_text(21.0) == "21"
    assert display_text(21.5) == "21.5"
    assert display_text(True) == "true"
    assert numeric("21.5") == 21.5
    assert numeric(True) == 1.0
    assert numeric("nan") is None
    assert numeric(MISSING) is None


def test_every_filter_is_documented_with_its_arity() -> None:
    for name, (_function, low, high, usage) in FILTERS.items():
        assert usage.startswith(name)
        assert 0 <= low <= high


def test_fuzz_never_raises_anything_but_extract_error() -> None:
    rng = random.Random(1234)  # noqa: S311 - reproducible fuzzing
    alphabet = string.ascii_letters + string.digits + " .[]|()'\",$-_%\\"
    pieces = [*FILTERS, "data", "temp", "[0]", "['k']", "|", "(", ")", "'x'", "1", ","]
    for _ in range(3000):
        if rng.random() < 0.5:
            text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))
        else:
            text = " ".join(rng.choice(pieces) for _ in range(rng.randint(1, 12)))
        try:
            extractor = compile_expression(text)
        except ExtractError:
            continue
        extractor.apply(DOC)
        extractor.apply([1, "a", None])
