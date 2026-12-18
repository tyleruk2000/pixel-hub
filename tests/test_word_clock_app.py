from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from pixelhub.apps.word_clock import WordClockApp, WordClockConfig
from pixelhub.render import Canvas
from pixelhub.sdk import Preferences, RenderContext, RenderProfile, UpdateContext
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 11, 28, 21, 37, 38, tzinfo=UTC)


@pytest.mark.parametrize(
    ("hour", "minute", "phrase"),
    [
        (0, 0, "midnight"),
        (11, 0, "eleven o'clock"),
        (12, 0, "noon"),
        (12, 1, "one minute past noon"),
        (1, 15, "quarter past one"),
        (5, 25, "twenty-five minutes past five"),
        (10, 30, "half past ten"),
        (11, 31, "twenty-nine minutes to noon"),
        (21, 37, "twenty-three minutes to ten"),
        (23, 45, "quarter to midnight"),
        (23, 59, "one minute to midnight"),
    ],
)
def test_words(hour: int, minute: int, phrase: str) -> None:
    app = WordClockApp(WordClockConfig(timezone="UTC"))
    now = NOW.replace(hour=hour, minute=minute)
    asyncio.run(app.update(UpdateContext(now, lambda: None)))
    assert app.state()["phrase"] == phrase
    assert app.state()["time"] == f"{hour:02}:{minute:02}"


def test_timezones_and_dst_transition() -> None:
    following = WordClockApp(WordClockConfig(timezone=""))
    fixed = WordClockApp(WordClockConfig(timezone="Asia/Tokyo"))
    preferences = Preferences(timezone=ZoneInfo("Europe/London"))
    now = datetime(2026, 10, 25, 0, 59, 59, 112, tzinfo=UTC)
    ctx = RenderContext(now.astimezone(preferences.timezone), 128, 64, 100, lambda: None)
    tick = following.next_change(ctx)
    assert tick == datetime(2026, 10, 25, 1, 0, tzinfo=UTC)
    for app in (following, fixed):
        asyncio.run(app.update(UpdateContext(tick, lambda: None, preferences)))
    assert following.state()["iso"] == "2026-10-25T01:00+00:00"
    assert following.state()["phrase"] == "one o'clock"
    assert fixed.state()["phrase"] == "ten o'clock"
    assert fixed.state()["timezone"] == "Asia/Tokyo"
    with pytest.raises(ValidationError):
        WordClockConfig(timezone="Mars/Olympus")


def test_every_minute_fits_compact_matrix() -> None:
    app = WordClockApp(WordClockConfig(timezone="UTC"))
    for hour in range(24):
        for minute in range(60):
            canvas = Canvas(64, 32)
            app.render(
                canvas,
                RenderContext(NOW.replace(hour=hour, minute=minute), 64, 32, 100, lambda: None),
            )
            box = canvas.image.getbbox()
            assert box is not None
            assert 0 < box[0] < box[2] < 64
            assert 0 < box[1] < box[3] < 32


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
    app = WordClockApp(WordClockConfig(timezone="Europe/London"))
    canvas = Canvas(width, height)
    ctx = RenderContext(NOW, width, height, 100, lambda: None, profile=profile)
    app.render(canvas, ctx)
    if profile is RenderProfile.EINK:
        assert {c for _, c in canvas.image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
    assert_golden(canvas.image, f"word_clock_{width}x{height}_{profile.value}", tmp_path)
