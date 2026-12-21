from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import ValidationError

from pixelhub.apps.message import FALLBACK, MessageApp, MessageConfig, fit, sanitise
from pixelhub.render import Canvas, load_font
from pixelhub.sdk import Rect, RenderContext
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 11, 28, 21, 47, 38, tzinfo=UTC)
LONG = "Happy birthday Zoë! Cake in the kitchen at four 🎂"


def render(width: int, height: int, now: datetime = NOW, **values: Any) -> Canvas:
    canvas = Canvas(width, height)
    MessageApp(MessageConfig.model_validate(values)).render(
        canvas, RenderContext(now, width, height, 100, lambda: None)
    )
    return canvas


def test_sanitise_keeps_covered_text_and_marks_the_rest() -> None:
    font = load_font("tom-thumb")
    assert sanitise("Zoë Łódź", load_font("4x6")) == "Zoë Łódź"
    assert sanitise("日本\tok🎂", font) == f"{FALLBACK}{FALLBACK}ok{FALLBACK}"
    assert FALLBACK in font  # the fallback itself is drawable, so it is visible


def test_auto_size_picks_the_largest_fitting_style() -> None:
    area = Rect(0, 0, 124, 60)
    assert (
        fit(["HI"], area, "auto", scroll=True).font.name,
        fit(["HI"], area, "auto", scroll=True).scale,
    ) == ("10x20", 3)
    small = fit(["HI"], area, "small", scroll=True)
    assert (small.font.name, small.scale) == ("5x8", 1)
    long = fit([LONG], area, "auto", scroll=True)
    assert long.scrolls
    assert long.scale == 1
    clipped = fit([LONG], area, "auto", scroll=False)
    assert not clipped.scrolls
    assert clipped.font.name == "tom-thumb"


def test_scrolling_is_deterministic_and_moves() -> None:
    first = render(128, 64, page_1=LONG).to_bytes()
    assert render(128, 64, page_1=LONG).to_bytes() == first
    assert render(128, 64, NOW + timedelta(seconds=0.5), page_1=LONG).to_bytes() != first


def test_pages_rotate_and_empty_messages_are_refused() -> None:
    a = render(128, 64, page_1="ONE", page_2="TWO", page_seconds=5)
    b = render(128, 64, NOW + timedelta(seconds=5), page_1="ONE", page_2="TWO", page_seconds=5)
    assert a.to_bytes() != b.to_bytes()
    with pytest.raises(ValidationError):
        MessageConfig(page_1=" | ")


@pytest.mark.parametrize(
    ("name", "values"),
    [
        ("default", {}),
        ("line", {"page_1": "HI", "border": "line", "color": "ice"}),
        ("double", {"page_1": "Back in|10 minutes|— Ana", "border": "double", "color": "phosphor"}),
        ("dots_left", {"page_1": "Bins out|Thursday", "border": "dots", "align": "left"}),
        ("corners_scroll", {"page_1": LONG, "border": "corners", "color": "#ff6090"}),
        ("small_right", {"page_1": "Quiet please|Recording", "size": "small", "align": "right"}),
    ],
)
@pytest.mark.parametrize("size", [(128, 64), (64, 32)])
def test_message_golden(
    tmp_path: Path, name: str, values: dict[str, Any], size: tuple[int, int]
) -> None:
    width, height = size
    assert_golden(
        render(width, height, **values).image, f"message_{name}_{width}x{height}", tmp_path
    )
