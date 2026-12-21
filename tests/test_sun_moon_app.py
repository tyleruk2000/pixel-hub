"""Sun & moon: astronomy against published values, and goldens.

References: sun times from the NOAA solar calculator / timeanddate.com (rounded to the
minute); principal moon phases from NASA eclipse instants (an eclipse happens at new or
full moon) and the US Naval Observatory phase tables.
"""

from __future__ import annotations

import math
import zoneinfo
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from pixelhub.apps.astronomy import (
    elongation,
    illumination,
    moon_now,
    next_phase,
    phase_name,
    solar_elevation,
    sun_day,
)
from pixelhub.apps.sun_moon import SunMoonApp, SunMoonConfig
from pixelhub.render import Canvas
from pixelhub.sdk import Location, Preferences, RenderContext, UpdateContext
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

LONDON = (51.5074, -0.1278, "Europe/London")
REYKJAVIK = (64.1466, -21.9426, "Atlantic/Reykjavik")
SYDNEY = (-33.8688, 151.2093, "Australia/Sydney")
TROMSO = (69.6492, 18.9553, "Europe/Oslo")
TOLERANCE = timedelta(minutes=3)


def local(at: datetime | None, zone: str) -> str:
    assert at is not None
    return at.astimezone(zoneinfo.ZoneInfo(zone)).strftime("%H:%M")


def close(at: datetime | None, zone: str, expected: str) -> bool:
    assert at is not None
    hours, minutes = (int(p) for p in expected.split(":"))
    shown = at.astimezone(zoneinfo.ZoneInfo(zone))
    want = shown.replace(hour=hours, minute=minutes, second=0, microsecond=0)
    gap = abs(shown - want)
    return min(gap, abs(gap - timedelta(days=1))) <= TOLERANCE


@pytest.mark.parametrize(
    ("place", "day", "expected"),
    [
        (LONDON, date(2026, 6, 21), ("04:43", "21:21", "03:57", "22:08", "13:02")),
        (LONDON, date(2026, 12, 21), ("08:04", "15:53", "07:24", "16:33", "11:58")),
        (REYKJAVIK, date(2026, 12, 21), ("11:22", "15:29", "10:04", "16:48", "13:25")),
        (SYDNEY, date(2026, 12, 21), ("05:41", "20:05", "05:12", "20:34", "12:53")),
    ],
)
def test_sun_times_match_published_tables(
    place: tuple[float, float, str], day: date, expected: tuple[str, str, str, str, str]
) -> None:
    """Expected: rise, set, civil dawn, civil dusk, solar noon (local times)."""
    lat, lon, zone = place
    rise, set_, dawn, dusk, noon = expected
    sun = sun_day(day, lat, lon)
    for at, want in (
        (sun.sunrise, rise),
        (sun.sunset, set_),
        (sun.dawn, dawn),
        (sun.dusk, dusk),
        (sun.noon, noon),
    ):
        assert close(at, zone, want), (local(at, zone), want)


def test_midsummer_reykjavik_sets_after_midnight_with_no_civil_night() -> None:
    lat, lon, zone = REYKJAVIK
    sun = sun_day(date(2026, 6, 21), lat, lon)
    assert close(sun.sunrise, zone, "02:55")
    assert close(sun.sunset, zone, "00:04")
    assert (sun.dawn, sun.dusk) == (None, None)  # the sun never gets 6° below the horizon
    assert sun.length > timedelta(hours=21)


def test_polar_day_and_night() -> None:
    lat, lon, _ = TROMSO
    summer, winter = sun_day(date(2026, 6, 21), lat, lon), sun_day(date(2026, 12, 21), lat, lon)
    assert (summer.polar, summer.length) == ("day", timedelta(hours=24))
    assert (winter.polar, winter.length, winter.sunrise) == ("night", timedelta(0), None)
    assert winter.dawn is not None  # civil twilight still happens at midday
    assert -4 < winter.noon_elevation < -2


def test_solar_elevation() -> None:
    lat, lon, _ = LONDON
    noon = sun_day(date(2026, 6, 21), lat, lon).noon
    assert solar_elevation(noon, lat, lon) == pytest.approx(90 - lat + 23.44, abs=0.1)
    assert solar_elevation(noon + timedelta(hours=12), lat, lon) < -14


@pytest.mark.parametrize(
    ("instant", "target"),
    [
        (datetime(2017, 8, 21, 18, 30, tzinfo=UTC), 0.0),  # total solar eclipse
        (datetime(2024, 4, 8, 18, 21, tzinfo=UTC), 0.0),  # total solar eclipse
        (datetime(2022, 11, 8, 11, 2, tzinfo=UTC), 180.0),  # total lunar eclipse
        (datetime(2025, 3, 14, 6, 55, tzinfo=UTC), 180.0),  # total lunar eclipse
        (datetime(2024, 1, 18, 3, 53, tzinfo=UTC), 90.0),  # first quarter (USNO)
        (datetime(2026, 11, 24, 14, 53, tzinfo=UTC), 180.0),  # full moon (USNO)
    ],
)
def test_moon_phases_within_an_hour(instant: datetime, target: float) -> None:
    found = next_phase(instant - timedelta(days=3), target)
    assert abs(found - instant) < timedelta(hours=1)
    lit = illumination(elongation(instant))
    assert lit == pytest.approx((1 - math.cos(math.radians(target))) / 2, abs=0.01)


def test_phase_names() -> None:
    assert [phase_name(e) for e in (0, 3, 30, 90, 120, 180, 250, 270, 300, 357)] == [
        "NEW MOON",
        "NEW MOON",
        "WAXING CRESCENT",
        "FIRST QUARTER",
        "WAXING GIBBOUS",
        "FULL MOON",
        "WANING GIBBOUS",
        "LAST QUARTER",
        "WANING CRESCENT",
        "NEW MOON",
    ]


def test_moon_now_next_events_are_in_order() -> None:
    now = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    moon = moon_now(now)
    assert moon.name == "WANING GIBBOUS"
    assert now < moon.next_new < moon.next_full
    assert moon.next_full - moon.next_new < timedelta(days=16)


PREFS = {
    "london": Preferences(
        timezone=zoneinfo.ZoneInfo("Europe/London"), location=Location("London", *LONDON[:2])
    ),
    "sydney": Preferences(
        timezone=zoneinfo.ZoneInfo("Australia/Sydney"), location=Location("Sydney", *SYDNEY[:2])
    ),
    "tromso": Preferences(
        timezone=zoneinfo.ZoneInfo("Europe/Oslo"), location=Location("Tromso", *TROMSO[:2])
    ),
    "none": Preferences(timezone=zoneinfo.ZoneInfo("Europe/London")),
}


async def test_state_without_and_with_location() -> None:
    app = SunMoonApp(SunMoonConfig())
    now = datetime(2026, 11, 28, 14, 47, tzinfo=UTC)
    await app.update(UpdateContext(now, lambda: None, PREFS["none"]))
    assert app.state()["sun"] is None
    assert app.state()["moon"]["phase"] == "WANING GIBBOUS"
    await app.update(UpdateContext(now, lambda: None, PREFS["london"]))
    assert app.state()["sun"]["polar"] is None
    assert app.state()["sun"]["elevation"] == pytest.approx(7, abs=1)


@pytest.mark.parametrize(
    ("name", "prefs", "now"),
    [
        ("sun_day", "london", datetime(2026, 11, 28, 14, 47, 38, tzinfo=UTC)),
        ("sun_night", "london", datetime(2026, 11, 28, 22, 0, tzinfo=UTC)),
        ("sun_polar_night", "tromso", datetime(2026, 12, 21, 10, 40, tzinfo=UTC)),
        ("sun_noloc", "none", datetime(2026, 11, 28, 14, 47, 38, tzinfo=UTC)),
        ("moon_gibbous", "london", datetime(2026, 11, 28, 14, 47, 38, tzinfo=UTC)),
        ("moon_crescent_south", "sydney", datetime(2026, 12, 12, 9, 0, tzinfo=UTC)),
        ("moon_quarter", "london", datetime(2024, 1, 18, 3, 53, tzinfo=UTC)),
    ],
)
@pytest.mark.parametrize("size", [(128, 64), (64, 32)])
def test_sun_moon_golden(
    tmp_path: Path, name: str, prefs: str, now: datetime, size: tuple[int, int]
) -> None:
    width, height = size
    pages = name.split("_", 1)[0]  # "sun_..." or "moon_..."
    canvas = Canvas(width, height)
    app = SunMoonApp(SunMoonConfig.model_validate({"pages": pages}))
    app.render(canvas, RenderContext(now, width, height, 100, lambda: None, PREFS[prefs]))
    assert_golden(canvas.image, f"sun_moon_{name}_{width}x{height}", tmp_path)
