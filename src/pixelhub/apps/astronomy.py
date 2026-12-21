"""Compact, local astronomy for the sun & moon app (no network).

Sun: the NOAA solar calculator equations already used by the scheduler
(``pixelhub.scheduler.solar``: declination and equation of time after Meeus) give
sunrise/sunset there; here the same terms give solar noon, civil twilight (centre
6° below the horizon) and the elevation at any instant.

Moon: Jean Meeus, *Astronomical Algorithms* (2nd ed., 1998). The Moon's geocentric
longitude from the 13 largest periodic terms of chapter 47 (error about 0.3°, i.e.
about 35 minutes in the time of a phase), the Sun's from chapter 25's low-precision
formula, and the illuminated fraction ``k = (1 - cos E) / 2`` from the elongation ``E``
(chapter 48 with the phase angle taken as ``180° - E``; error under 1 %).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from pixelhub.scheduler.solar import (
    _declination_and_eot,
    _julian_century,
    sun_times,
)

CIVIL_TWILIGHT = -6.0
"""Degrees: the sun's centre at civil dawn and dusk."""
SYNODIC_MONTH = 29.530588853
"""Mean days from new moon to new moon."""
ELONGATION_RATE = 360.0 / SYNODIC_MONTH
"""Mean degrees per day the Moon gains on the Sun."""
PRINCIPAL_HALF_WIDTH = 6.1
"""Degrees of elongation either side of a principal phase that carry its name (~12 h)."""


# -- sun ------------------------------------------------------------------------------------


def solar_elevation(at: datetime, latitude: float, longitude: float) -> float:
    """The sun's geometric elevation in degrees (no refraction)."""
    declination, eot = _declination_and_eot(_julian_century(at))
    utc = at.astimezone(UTC)
    minutes = utc.hour * 60 + utc.minute + utc.second / 60
    hour_angle = math.radians((minutes + eot + 4 * longitude) / 4 - 180)
    lat, dec = math.radians(latitude), math.radians(declination)
    cos_zenith = math.sin(lat) * math.sin(dec) + math.cos(lat) * math.cos(dec) * math.cos(
        hour_angle
    )
    return 90.0 - math.degrees(math.acos(max(-1.0, min(1.0, cos_zenith))))


def solar_noon(day: date, longitude: float) -> datetime:
    """When the sun crosses the meridian on the local calendar ``day`` (UTC)."""
    midnight = datetime.combine(day, time(), tzinfo=UTC)
    noon = midnight + timedelta(hours=12)
    for _ in range(2):
        _, eot = _declination_and_eot(_julian_century(noon))
        noon = midnight + timedelta(minutes=720 - 4 * longitude - eot)
    return noon


def _crossing(
    day: date, latitude: float, longitude: float, altitude: float, sign: int
) -> datetime | None:
    """When the sun's centre is at ``altitude`` rising (``sign`` -1) or setting (+1)."""
    noon = solar_noon(day, longitude)
    estimate = noon
    for _ in range(2):
        declination, _ = _declination_and_eot(_julian_century(estimate))
        lat, dec = math.radians(latitude), math.radians(declination)
        cos_h = (math.sin(math.radians(altitude)) - math.sin(lat) * math.sin(dec)) / (
            math.cos(lat) * math.cos(dec)
        )
        if not -1.0 <= cos_h <= 1.0:
            return None
        estimate = noon + timedelta(minutes=sign * 4 * math.degrees(math.acos(cos_h)))
    return estimate


@dataclass(frozen=True, slots=True)
class SunDay:
    """One local day of the sun at a place; times are UTC, None when it does not happen."""

    sunrise: datetime | None
    sunset: datetime | None
    dawn: datetime | None
    """Civil dawn."""
    dusk: datetime | None
    noon: datetime
    noon_elevation: float
    polar: Literal["day", "night"] | None

    @property
    def length(self) -> timedelta:
        """Time between sunrise and sunset (24 h in polar day, 0 in polar night)."""
        if self.sunrise is not None and self.sunset is not None:
            return self.sunset - self.sunrise
        return timedelta(hours=24) if self.polar == "day" else timedelta(0)


def sun_day(day: date, latitude: float, longitude: float) -> SunDay:
    times = sun_times(day, latitude, longitude)
    noon = solar_noon(day, longitude)
    return SunDay(
        sunrise=times.sunrise,
        sunset=times.sunset,
        dawn=_crossing(day, latitude, longitude, CIVIL_TWILIGHT, -1),
        dusk=_crossing(day, latitude, longitude, CIVIL_TWILIGHT, +1),
        noon=noon,
        noon_elevation=solar_elevation(noon, latitude, longitude),
        polar=times.polar,
    )


# -- moon -----------------------------------------------------------------------------------

_MOON_TERMS: tuple[tuple[float, int, int, int, int], ...] = (
    # (coefficient in degrees, multiples of D, M, M', F): Meeus table 47.A, largest terms
    (6.288774, 0, 0, 1, 0),
    (1.274027, 2, 0, -1, 0),
    (0.658314, 2, 0, 0, 0),
    (0.213618, 0, 0, 2, 0),
    (-0.185116, 0, 1, 0, 0),
    (-0.114332, 0, 0, 0, 2),
    (0.058793, 2, 0, -2, 0),
    (0.057066, 2, -1, -1, 0),
    (0.053322, 2, 0, 1, 0),
    (0.045758, 2, -1, 0, 0),
    (-0.040923, 0, 1, -1, 0),
    (-0.034720, 1, 0, 0, 0),
    (-0.030383, 0, 1, 1, 0),
)


def elongation(at: datetime) -> float:
    """The Moon's longitude minus the Sun's, 0-360° (0 new, 90 first quarter, 180 full)."""
    t = _julian_century(at)
    moon_mean = 218.3164477 + 481267.88123421 * t
    d = math.radians(297.8501921 + 445267.1114034 * t)
    m = math.radians(357.5291092 + 35999.0502909 * t)
    mp = math.radians(134.9633964 + 477198.8675055 * t)
    f = math.radians(93.2720950 + 483202.0175233 * t)
    moon = moon_mean + sum(
        c * math.sin(a * d + b * m + p * mp + q * f) for c, a, b, p, q in _MOON_TERMS
    )
    sun = (
        280.46646
        + 36000.76983 * t
        + (1.914602 - 0.004817 * t) * math.sin(m)
        + 0.019993 * math.sin(2 * m)
        + 0.000289 * math.sin(3 * m)
    )
    return (moon - sun) % 360.0


def illumination(elong: float) -> float:
    """Illuminated fraction of the disc, 0-1."""
    return (1.0 - math.cos(math.radians(elong))) / 2.0


PHASE_NAMES = (
    "NEW MOON",
    "WAXING CRESCENT",
    "FIRST QUARTER",
    "WAXING GIBBOUS",
    "FULL MOON",
    "WANING GIBBOUS",
    "LAST QUARTER",
    "WANING CRESCENT",
)


def phase_name(elong: float) -> str:
    """Principal phases within about 12 hours of the instant; the in-between names elsewhere."""
    nearest = round(elong / 90.0) % 4
    if abs((elong - nearest * 90.0 + 180.0) % 360.0 - 180.0) <= PRINCIPAL_HALF_WIDTH:
        return PHASE_NAMES[nearest * 2]
    return PHASE_NAMES[int(elong // 90.0) * 2 + 1]


def next_phase(after: datetime, target: float) -> datetime:
    """The next instant after ``after`` when the elongation is ``target`` degrees."""
    ahead = (target - elongation(after)) % 360.0 or 360.0
    at = after + timedelta(days=ahead / ELONGATION_RATE)
    for _ in range(4):
        error = (target - elongation(at) + 180.0) % 360.0 - 180.0
        at += timedelta(days=error / ELONGATION_RATE)
    return at


@dataclass(frozen=True, slots=True)
class MoonNow:
    elongation: float
    illumination: float
    name: str
    age_days: float
    """Approximate days since new moon (elongation over the mean rate)."""
    next_new: datetime
    next_full: datetime

    @property
    def waxing(self) -> bool:
        return self.elongation < 180.0  # noqa: PLR2004


def moon_now(at: datetime) -> MoonNow:
    elong = elongation(at)
    return MoonNow(
        elong,
        illumination(elong),
        phase_name(elong),
        elong / ELONGATION_RATE,
        next_phase(at, 0.0),
        next_phase(at, 180.0),
    )
