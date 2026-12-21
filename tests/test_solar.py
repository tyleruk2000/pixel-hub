"""Sunrise and sunset against published tables, polar days and nights, and the
brightness schedule built on them."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from pixelhub.scheduler.brightness import scheduled_brightness
from pixelhub.scheduler.model import BrightnessPoint
from pixelhub.scheduler.solar import sun_times
from pixelhub.sdk import Location

TOLERANCE = timedelta(minutes=2)

LONDON = (51.5074, -0.1278, "Europe/London")
REYKJAVIK = (64.1466, -21.9426, "Atlantic/Reykjavik")
SYDNEY = (-33.8688, 151.2093, "Australia/Sydney")
NEW_YORK = (40.7128, -74.0060, "America/New_York")


# Published local times (timeanddate.com / NOAA solar calculator; they vary by a minute
# from year to year).
@pytest.mark.parametrize(
    ("place", "day", "sunrise", "sunset"),
    [
        (LONDON, date(2026, 6, 21), "2026-06-21 04:43", "2026-06-21 21:21"),
        (LONDON, date(2026, 12, 21), "2026-12-21 08:04", "2026-12-21 15:53"),
        (LONDON, date(2026, 3, 20), "2026-03-20 06:03", "2026-03-20 18:13"),
        (REYKJAVIK, date(2026, 6, 21), "2026-06-21 02:55", "2026-06-22 00:03"),
        (REYKJAVIK, date(2026, 12, 21), "2026-12-21 11:22", "2026-12-21 15:29"),
        (SYDNEY, date(2026, 12, 21), "2026-12-21 05:41", "2026-12-21 20:05"),
        (SYDNEY, date(2026, 6, 21), "2026-06-21 07:00", "2026-06-21 16:54"),
        (NEW_YORK, date(2026, 6, 21), "2026-06-21 05:25", "2026-06-21 20:31"),
    ],
)
def test_matches_published_times(
    place: tuple[float, float, str], day: date, sunrise: str, sunset: str
) -> None:
    lat, lon, zone = place
    tz = ZoneInfo(zone)
    times = sun_times(day, lat, lon)
    assert times.polar is None
    assert times.sunrise is not None
    assert times.sunset is not None
    assert abs(times.sunrise - datetime.fromisoformat(sunrise).replace(tzinfo=tz)) < TOLERANCE
    assert abs(times.sunset - datetime.fromisoformat(sunset).replace(tzinfo=tz)) < TOLERANCE


def test_polar_day_and_night() -> None:
    tromso = (69.6492, 18.9553)
    assert sun_times(date(2026, 6, 21), *tromso).polar == "day"
    assert sun_times(date(2026, 12, 21), *tromso).polar == "night"
    winter = sun_times(date(2026, 12, 21), *tromso)
    assert (winter.sunrise, winter.sunset) == (None, None)
    # The southern hemisphere has them the other way round.
    assert sun_times(date(2026, 6, 21), -75.0, 0.0).polar == "night"
    assert sun_times(date(2026, 12, 21), -75.0, 0.0).polar == "day"
    assert sun_times(date(2026, 6, 21), 90.0, 0.0).polar == "day"


def points(*specs: dict[str, Any]) -> list[BrightnessPoint]:
    return [BrightnessPoint.model_validate(s) for s in specs]


LONDON_TZ = ZoneInfo("Europe/London")
HOME = Location("London", LONDON[0], LONDON[1])


def test_time_points_carry_over_midnight() -> None:
    schedule = points({"time": "07:00", "brightness": 80}, {"time": "22:00", "brightness": 10})
    level, change = scheduled_brightness(
        schedule, datetime(2026, 11, 28, 2, 0, tzinfo=UTC), LONDON_TZ, None
    )
    assert (level, change) == (10, datetime(2026, 11, 28, 7, 0, tzinfo=UTC))
    level, change = scheduled_brightness(
        schedule, datetime(2026, 11, 28, 12, 0, tzinfo=UTC), LONDON_TZ, None
    )
    assert (level, change) == (80, datetime(2026, 11, 28, 22, 0, tzinfo=UTC))


def test_sun_points_with_offsets() -> None:
    schedule = points(
        {"at": "sunrise", "brightness": 80}, {"at": "sunset", "offset_min": 30, "brightness": 15}
    )
    sun = sun_times(date(2026, 6, 21), LONDON[0], LONDON[1])
    assert sun.sunrise is not None
    assert sun.sunset is not None
    noon = datetime(2026, 6, 21, 12, 0, tzinfo=UTC)
    level, change = scheduled_brightness(schedule, noon, LONDON_TZ, HOME)
    assert (level, change) == (80, sun.sunset + timedelta(minutes=30))
    level, change = scheduled_brightness(
        schedule, sun.sunrise - timedelta(minutes=1), LONDON_TZ, HOME
    )
    assert level == 15
    assert change == sun.sunrise


def test_polar_night_keeps_the_after_sunset_level_all_day() -> None:
    schedule = points({"at": "sunrise", "brightness": 80}, {"at": "sunset", "brightness": 15})
    tromso = Location("Tromsø", 69.6492, 18.9553)
    noon = datetime(2026, 12, 21, 11, 0, tzinfo=UTC)
    level, _ = scheduled_brightness(schedule, noon, ZoneInfo("Europe/Oslo"), tromso)
    assert level == 15
    midsummer = datetime(2026, 6, 21, 23, 0, tzinfo=UTC)
    level, _ = scheduled_brightness(schedule, midsummer, ZoneInfo("Europe/Oslo"), tromso)
    assert level == 80


def test_sun_points_without_location_are_skipped() -> None:
    schedule = points({"at": "sunrise", "brightness": 80}, {"time": "21:00", "brightness": 20})
    level, change = scheduled_brightness(
        schedule, datetime(2026, 11, 28, 12, 0, tzinfo=UTC), LONDON_TZ, None
    )
    assert (level, change) == (20, None)  # only one level: nothing ever changes
    only_sun = points({"at": "sunset", "brightness": 20})
    assert scheduled_brightness(only_sun, datetime(2026, 11, 28, tzinfo=UTC), LONDON_TZ, None) == (
        None,
        None,
    )
