"""Sunrise and sunset from latitude and longitude, computed locally.

The NOAA Global Monitoring Laboratory's solar calculator equations (after Meeus,
*Astronomical Algorithms*): solar declination and the equation of time from the
Julian century, then the hour angle at which the sun's centre is 0.833° below
the horizon (refraction plus the solar radius). Each event is refined once at
its own time, which keeps results within about a minute of published tables
between the polar circles. At high latitudes the sun may not rise or set on a
date; that is reported as polar day or polar night instead of a time.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from typing import Literal

SUN_ALTITUDE = -0.833
"""Degrees: apparent sunrise/sunset (34' refraction + 16' semi-diameter)."""
J2000 = 2451545.0
UNIX_EPOCH_JD = 2440587.5

Polar = Literal["day", "night"]


@dataclass(frozen=True, slots=True)
class SunTimes:
    sunrise: datetime | None
    sunset: datetime | None
    polar: Polar | None = None
    """``day``: the sun stays up all day; ``night``: it never rises."""


def _julian_century(instant: datetime) -> float:
    jd = instant.timestamp() / 86400.0 + UNIX_EPOCH_JD
    return (jd - J2000) / 36525.0


def _declination_and_eot(t: float) -> tuple[float, float]:
    """Solar declination (degrees) and equation of time (minutes) at Julian century ``t``."""
    mean_long = (280.46646 + t * (36000.76983 + t * 0.0003032)) % 360
    mean_anom = 357.52911 + t * (35999.05029 - 0.0001537 * t)
    ecc = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
    m = math.radians(mean_anom)
    centre = (
        math.sin(m) * (1.914602 - t * (0.004817 + 0.000014 * t))
        + math.sin(2 * m) * (0.019993 - 0.000101 * t)
        + math.sin(3 * m) * 0.000289
    )
    true_long = mean_long + centre
    omega = math.radians(125.04 - 1934.136 * t)
    apparent_long = true_long - 0.00569 - 0.00478 * math.sin(omega)
    mean_obliq = 23 + (26 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60) / 60
    obliq = math.radians(mean_obliq + 0.00256 * math.cos(omega))
    declination = math.degrees(math.asin(math.sin(obliq) * math.sin(math.radians(apparent_long))))
    y = math.tan(obliq / 2) ** 2
    l0 = math.radians(mean_long)
    eot = 4 * math.degrees(
        y * math.sin(2 * l0)
        - 2 * ecc * math.sin(m)
        + 4 * ecc * y * math.sin(m) * math.cos(2 * l0)
        - 0.5 * y * y * math.sin(4 * l0)
        - 1.25 * ecc * ecc * math.sin(2 * m)
    )
    return declination, eot


def _hour_angle(latitude: float, declination: float) -> float | None:
    """Degrees from solar noon to sunrise/sunset; None if the sun does not cross the horizon."""
    lat, dec = math.radians(latitude), math.radians(declination)
    cos_h = (math.sin(math.radians(SUN_ALTITUDE)) - math.sin(lat) * math.sin(dec)) / (
        math.cos(lat) * math.cos(dec)
    )
    if not -1.0 <= cos_h <= 1.0:
        return None
    return math.degrees(math.acos(cos_h))


def _event(midnight: datetime, latitude: float, longitude: float, sign: int) -> datetime | None:
    """Sunrise (``sign`` -1) or sunset (+1) on the date starting at UTC ``midnight``."""
    estimate = midnight + timedelta(hours=12)  # first pass: solar noon-ish
    for _ in range(2):
        declination, eot = _declination_and_eot(_julian_century(estimate))
        angle = _hour_angle(latitude, declination)
        if angle is None:
            return None
        minutes = 720 - 4 * longitude - eot + sign * 4 * angle
        estimate = midnight + timedelta(minutes=minutes)
    return estimate


@lru_cache(maxsize=64)
def sun_times(day: date, latitude: float, longitude: float) -> SunTimes:
    """Sunrise and sunset for the calendar ``day`` at a place (degrees; east and north +).

    ``day`` is the local date: solar noon is taken from the longitude, so the result
    belongs to that date for any sensible time zone. Times are UTC.
    """
    midnight = datetime.combine(day, time(), tzinfo=UTC)
    sunrise = _event(midnight, latitude, longitude, -1)
    sunset = _event(midnight, latitude, longitude, +1)
    if sunrise is not None and sunset is not None:
        return SunTimes(sunrise, sunset)
    declination, _ = _declination_and_eot(_julian_century(midnight + timedelta(hours=12)))
    # Sun on the same side of the equator as the place: it never sets; otherwise never rises.
    polar: Polar = "day" if (declination > 0) == (latitude > 0) else "night"
    return SunTimes(None, None, polar)
