from __future__ import annotations

import zoneinfo
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import ValidationError

from pixelhub.apps.world_clocks import (
    DAY,
    NIGHT,
    TWILIGHT,
    WorldClocksApp,
    WorldClocksConfig,
    city_times,
    format_time,
    sky_color,
)
from pixelhub.render import Canvas
from pixelhub.sdk import Preferences, RenderContext, UpdateContext
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 11, 28, 21, 47, 38, tzinfo=UTC)
PREFS = Preferences(timezone=zoneinfo.ZoneInfo("Europe/London"))
SIX = {"zone_5": "America/Los_Angeles", "zone_6": "Asia/Kolkata", "city_6": "Delhi"}


def config(**values: Any) -> WorldClocksConfig:
    return WorldClocksConfig.model_validate(values)


def test_day_offsets_are_relative_to_home() -> None:
    rows = city_times(config(), NOW, PREFS)
    assert [(c.label, c.day_offset, c.home) for c in rows] == [
        ("LONDON", 0, True),
        ("NEW YORK", 0, False),
        ("TOKYO", 1, False),
        ("SYDNEY", 1, False),
    ]
    tokyo_home = city_times(config(home=3), NOW, PREFS)
    assert [c.day_offset for c in tokyo_home] == [-1, -1, 0, 0]


def test_home_not_in_list_compares_with_the_system_zone() -> None:
    rows = city_times(
        config(zone_1="Asia/Tokyo", zone_2="Australia/Sydney", zone_3=None, zone_4=None), NOW, PREFS
    )
    assert not any(c.home for c in rows)
    assert [c.day_offset for c in rows] == [1, 1]


def test_needs_two_zones_and_valid_names() -> None:
    with pytest.raises(ValidationError):
        config(zone_2=None, zone_3=None, zone_4=None)
    with pytest.raises(ValidationError):
        config(zone_1="Mars/Olympus")
    assert config(zone_4="").zone_4 is None


def test_sky_colour_from_local_hour() -> None:
    assert [sky_color(h) for h in (3, 6, 12, 19, 22)] == [NIGHT, TWILIGHT, DAY, TWILIGHT, NIGHT]


def test_twelve_hour_format() -> None:
    assert format_time(datetime(2026, 1, 1, 0, 5, tzinfo=UTC), 12) == "12:05A"
    assert format_time(datetime(2026, 1, 1, 13, 5, tzinfo=UTC), 12) == "1:05P"


async def test_state() -> None:
    app = WorldClocksApp(config())
    await app.update(UpdateContext(NOW, lambda: None, PREFS))
    first = app.state()["cities"][2]
    assert (first["label"], first["local"], first["day_offset"]) == (
        "TOKYO",
        "2026-11-29T06:47:38+09:00",
        1,
    )


@pytest.mark.parametrize(
    ("name", "values", "now"),
    [
        ("four", {}, NOW),
        ("two_12h", {"zone_3": None, "zone_4": None, "hour_format": 12}, NOW),
        ("six_page1", SIX, NOW),
        ("six_page2", SIX, NOW + timedelta(seconds=8)),
    ],
)
@pytest.mark.parametrize("size", [(128, 64), (64, 32)])
def test_world_clocks_golden(
    tmp_path: Path, name: str, values: dict[str, Any], now: datetime, size: tuple[int, int]
) -> None:
    width, height = size
    canvas = Canvas(width, height)
    WorldClocksApp(config(**values)).render(
        canvas, RenderContext(now, width, height, 100, lambda: None, PREFS)
    )
    assert_golden(canvas.image, f"world_clocks_{name}_{width}x{height}", tmp_path)
