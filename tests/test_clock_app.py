from __future__ import annotations

import asyncio
import zoneinfo
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import ValidationError

from pixelhub.apps.clock import ClockApp, ClockConfig
from pixelhub.render import Canvas
from pixelhub.sdk import Preferences, RenderContext, UpdateContext
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 11, 28, 21, 47, 38, tzinfo=UTC)


def render(width: int, height: int, now: datetime = NOW, **config: Any) -> Canvas:
    app = ClockApp(ClockConfig.model_validate({"timezone": "Europe/London", **config}))
    canvas = Canvas(width, height)
    app.render(canvas, RenderContext(now, width, height, 100, lambda: None))
    return canvas


def ink_bounds(canvas: Canvas) -> tuple[int, int, int, int]:
    box = canvas.image.getbbox()
    assert box is not None
    return box


@pytest.mark.parametrize(
    ("name", "width", "height", "config"),
    [
        ("clock_128x64", 128, 64, {}),
        ("clock_128x64_seconds", 128, 64, {"show_seconds": True}),
        ("clock_128x64_12h_green", 128, 64, {"hour_format": 12, "color": "phosphor"}),
        ("clock_128x32", 128, 32, {}),
        ("clock_64x64_seconds", 64, 64, {"show_seconds": True}),
        ("clock_64x32", 64, 32, {}),
        ("clock_32x16", 32, 16, {}),
    ],
)
def test_clock_golden(
    tmp_path: Path, name: str, width: int, height: int, config: dict[str, Any]
) -> None:
    assert_golden(render(width, height, **config).image, name, tmp_path)


def test_layout_is_centred_at_128x64() -> None:
    left, top, right, bottom = ink_bounds(render(128, 64, seconds_ticker=False))
    assert abs(left - (128 - right)) <= 1
    assert abs(top - (64 - bottom)) <= 1


def test_digits_do_not_jitter_between_minutes() -> None:
    """Monospaced digits: the colon stays put whatever the time."""
    a = render(128, 64, datetime(2026, 1, 1, 11, 11, tzinfo=UTC), show_date=False, timezone="UTC")
    b = render(128, 64, datetime(2026, 1, 1, 20, 48, tzinfo=UTC), show_date=False, timezone="UTC")
    colon = [(x, y) for y in range(64) for x in range(60, 68) if a.get_pixel(x, y) != (0, 0, 0)]
    assert colon
    assert all(b.get_pixel(x, y) != (0, 0, 0) for x, y in colon)


def test_timezone_and_12_hour_clock() -> None:
    app = ClockApp(ClockConfig(timezone="America/New_York", hour_format=12))
    asyncio.run(app.update(UpdateContext(NOW, lambda: None)))
    assert app.state() == {
        "iso": "2026-11-28T16:47:38-05:00",
        "time": "4:47",
        "seconds": "38",
        "meridiem": "PM",
        "date": "SAT 28 NOV",
        "timezone": "America/New_York",
    }


def test_blinking_colon_is_off_on_odd_seconds() -> None:
    on = render(128, 64, NOW.replace(second=38), blink_colon=True, seconds_ticker=False)
    off = render(128, 64, NOW.replace(second=39), blink_colon=True, seconds_ticker=False)
    steady = render(128, 64, NOW.replace(second=39), seconds_ticker=False)
    assert on.to_bytes() == steady.to_bytes()
    assert off.to_bytes() != steady.to_bytes()


def test_drops_ticker_then_date_when_space_is_tight() -> None:
    full = render(32, 16)
    assert full.image.getbbox() is not None
    no_date = render(32, 16, show_date=False, seconds_ticker=False)
    assert full.to_bytes() == no_date.to_bytes()


@pytest.mark.parametrize(
    "config",
    [{"timezone": "Mars/Olympus"}, {"hour_format": 13}, {"color": "plaid"}, {"bogus": 1}],
)
def test_invalid_config(config: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ClockConfig.model_validate(config)


def test_empty_timezone_means_local() -> None:
    assert ClockConfig(timezone="").timezone is None
    canvas = Canvas(128, 64)
    ClockApp(ClockConfig()).render(canvas, RenderContext(NOW, 128, 64, 100, lambda: None))
    assert canvas.image.getbbox() is not None


def test_follows_system_preferences_unless_overridden() -> None:
    tokyo = Preferences(timezone=zoneinfo.ZoneInfo("Asia/Tokyo"), hour_format=12)
    follows = ClockApp(ClockConfig())
    asyncio.run(follows.update(UpdateContext(NOW, lambda: None, tokyo)))
    assert (follows.state()["time"], follows.state()["meridiem"]) == ("6:47", "AM")
    own = ClockApp(ClockConfig(timezone="Europe/London", hour_format=24))
    asyncio.run(own.update(UpdateContext(NOW, lambda: None, tokyo)))
    assert (own.state()["time"], own.state()["meridiem"]) == ("21:47", None)
    a, b = Canvas(128, 64), Canvas(128, 64)
    follows.render(a, RenderContext(NOW, 128, 64, 100, lambda: None, tokyo))
    own.render(b, RenderContext(NOW, 128, 64, 100, lambda: None, tokyo))
    assert a.to_bytes() != b.to_bytes()
