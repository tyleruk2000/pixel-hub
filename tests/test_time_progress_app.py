from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from pixelhub.apps.time_progress import TimeProgressApp, TimeProgressConfig
from pixelhub.render import Canvas
from pixelhub.sdk import Preferences, RenderContext, RenderProfile, UpdateContext
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 11, 11, 16, 42, 32, tzinfo=UTC)


def _state(now: datetime, **config: Any) -> dict[str, Any]:
    app = TimeProgressApp(TimeProgressConfig.model_validate(config))
    prefs = Preferences(timezone=ZoneInfo("Europe/London"))
    asyncio.run(app.update(UpdateContext(now, lambda: None, prefs)))
    return app.state()


@pytest.mark.parametrize(
    ("month", "day", "hours", "elapsed"),
    [(3, 29, 23, 11), (10, 25, 25, 13)],
)
def test_local_noon_on_clock_change_days(month: int, day: int, hours: int, elapsed: int) -> None:
    now = datetime(2026, month, day, 12, 0, 37, tzinfo=ZoneInfo("Europe/London"))
    state = _state(now, timezone="")
    assert state["day"]["total_seconds"] == hours * 3600
    assert state["day"]["elapsed_seconds"] == elapsed * 3600
    assert state["day"]["percent"] == pytest.approx(100 * elapsed / hours)
    assert state["week"]["total_seconds"] == (144 + hours) * 3600
    assert _state(now, timezone="UTC")["day"]["total_seconds"] == 86400


def test_week_start_and_year_boundary() -> None:
    sunday = datetime(2023, 1, 1, tzinfo=UTC)
    assert _state(sunday)["week"]["percent"] == pytest.approx(600 / 7)
    state = _state(sunday, week_start="sunday")
    for period in ("day", "week", "month", "year"):
        assert state[period]["percent"] == 0
        assert state[period]["start"] == "2023-01-01T00:00+00:00"
    assert state["week"]["end"] == "2023-01-08T00:00+00:00"
    assert _state(sunday, timezone="America/New_York")["year"]["percent"] > 99
    with pytest.raises(ValidationError):
        TimeProgressConfig.model_validate({"week_start": "whenever"})


def test_leap_day_and_last_minute() -> None:
    leap = _state(datetime(2024, 2, 29, 12, tzinfo=UTC))
    assert leap["year"]["total_seconds"] == 366 * 86400
    assert leap["month"]["percent"] == pytest.approx(100 * 28.5 / 29)
    assert leap["month"]["end"] == "2024-03-01T00:00+00:00"
    last = _state(datetime(2024, 12, 31, 23, 59, 59, tzinfo=UTC))
    assert 99.99 < last["year"]["percent"] < 100


def test_repeated_local_minute_advances_on_same_screen() -> None:
    app = TimeProgressApp(TimeProgressConfig(timezone="Europe/London"))
    now = datetime(2026, 10, 25, 1, 30, tzinfo=ZoneInfo("Europe/London"))
    asyncio.run(app.update(UpdateContext(now, lambda: None)))
    first = app.state()
    asyncio.run(app.update(UpdateContext(now.replace(fold=1), lambda: None)))
    second = app.state()
    assert first["iso"] == "2026-10-25T01:30+01:00"
    assert second["iso"] == "2026-10-25T01:30+00:00"
    assert second["day"]["elapsed_seconds"] - first["day"]["elapsed_seconds"] == 3600
    assert second["day"]["percent"] > first["day"]["percent"]


def test_next_change_and_stable_minute() -> None:
    app = TimeProgressApp(TimeProgressConfig(timezone="Europe/London"))
    now = datetime(2026, 10, 25, 0, 59, 59, 900, tzinfo=UTC)
    ctx = RenderContext(now.astimezone(ZoneInfo("Europe/London")), 64, 32, 100, lambda: None)
    assert app.next_change(ctx) == datetime(2026, 10, 25, 1, tzinfo=UTC)
    assert _state(now) == _state(now.replace(second=0, microsecond=0))


@pytest.mark.parametrize(
    ("width", "height", "profile"),
    [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (792, 272, RenderProfile.EINK),
        (272, 792, RenderProfile.EINK),
        (296, 128, RenderProfile.EINK),
        (128, 296, RenderProfile.EINK),
        (800, 480, RenderProfile.COLOUR),
        (240, 536, RenderProfile.COLOUR),
    ],
)
def test_golden(width: int, height: int, profile: RenderProfile, tmp_path: Path) -> None:
    app = TimeProgressApp(TimeProgressConfig(timezone="Europe/London"))
    canvas = Canvas(width, height)
    ctx = RenderContext(NOW, width, height, 100, lambda: None, profile=profile)
    app.render(canvas, ctx)
    if profile is RenderProfile.EINK:
        assert {c for _, c in canvas.image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
    assert_golden(canvas.image, f"time_progress_{width}x{height}_{profile.value}", tmp_path)
