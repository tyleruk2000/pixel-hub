"""The little astronomy the satellite app needs, written out so it can be tested.

Frames: SGP4 gives positions in TEME (true equator, mean equinox) in kilometres.
TEME is turned into Earth-fixed coordinates by Greenwich mean sidereal time (the
IAU-82 expression SGP4 itself uses; polar motion and the equation of the equinoxes
are ignored, a few tens of metres). The observer is a WGS-84 geodetic point. The Sun
is the Astronomical Almanac's low-precision series (about 0.01 degrees, 1950-2050).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime

Vector = tuple[float, float, float]

UNIX_EPOCH_JD = 2440587.5
J2000_JD = 2451545.0
WGS84_A_KM = 6378.137
WGS84_F = 1 / 298.257223563
WGS84_E2 = WGS84_F * (2 - WGS84_F)
AU_KM = 149_597_870.7
CIVIL_TWILIGHT = -6.0
"""Sun elevation (degrees) below which a sunlit satellite can be seen with the eye."""


def julian_date(at: datetime) -> float:
    return at.timestamp() / 86400.0 + UNIX_EPOCH_JD


def gmst(jd: float) -> float:
    """Greenwich mean sidereal time, radians in [0, 2 pi) (IAU-82, as in SGP4's gstime)."""
    t = (jd - J2000_JD) / 36525.0
    seconds = (
        -6.2e-6 * t**3 + 0.093104 * t**2 + (876600.0 * 3600.0 + 8640184.812866) * t + 67310.54841
    )
    return math.radians(seconds / 240.0) % (2 * math.pi)


def teme_to_ecef(r: Vector, jd: float) -> Vector:
    g = gmst(jd)
    c, s = math.cos(g), math.sin(g)
    return (c * r[0] + s * r[1], -s * r[0] + c * r[1], r[2])


def geodetic_to_ecef(latitude: float, longitude: float, height_km: float = 0.0) -> Vector:
    lat, lon = math.radians(latitude), math.radians(longitude)
    n = WGS84_A_KM / math.sqrt(1 - WGS84_E2 * math.sin(lat) ** 2)
    return (
        (n + height_km) * math.cos(lat) * math.cos(lon),
        (n + height_km) * math.cos(lat) * math.sin(lon),
        (n * (1 - WGS84_E2) + height_km) * math.sin(lat),
    )


def ecef_to_geodetic(r: Vector) -> tuple[float, float, float]:
    """(latitude, longitude, height km); a few fixed-point iterations converge to < 1 mm."""
    x, y, z = r
    p = math.hypot(x, y)
    lon = math.atan2(y, x)
    lat = math.atan2(z, p * (1 - WGS84_E2))
    height = 0.0
    for _ in range(5):
        n = WGS84_A_KM / math.sqrt(1 - WGS84_E2 * math.sin(lat) ** 2)
        height = p / math.cos(lat) - n
        lat = math.atan2(z, p * (1 - WGS84_E2 * n / (n + height)))
    return math.degrees(lat), math.degrees(lon), height


@dataclass(frozen=True, slots=True)
class Observer:
    latitude: float
    longitude: float
    height_km: float = 0.0

    @property
    def ecef(self) -> Vector:
        return geodetic_to_ecef(self.latitude, self.longitude, self.height_km)


@dataclass(frozen=True, slots=True)
class Look:
    azimuth: float
    """Degrees true, clockwise from north."""
    elevation: float
    range_km: float


def look_angles(observer: Observer, target_ecef: Vector) -> Look:
    """Azimuth, elevation and range of an Earth-fixed point from the observer."""
    ox, oy, oz = observer.ecef
    dx, dy, dz = target_ecef[0] - ox, target_ecef[1] - oy, target_ecef[2] - oz
    lat, lon = math.radians(observer.latitude), math.radians(observer.longitude)
    sl, cl, so, co = math.sin(lat), math.cos(lat), math.sin(lon), math.cos(lon)
    east = -so * dx + co * dy
    north = -sl * co * dx - sl * so * dy + cl * dz
    up = cl * co * dx + cl * so * dy + sl * dz
    rng = math.sqrt(dx * dx + dy * dy + dz * dz)
    return Look(
        math.degrees(math.atan2(east, north)) % 360.0,
        math.degrees(math.asin(max(-1.0, min(1.0, up / rng)))),
        rng,
    )


def sun_eci(jd: float) -> Vector:
    """The Sun's geocentric position (km), equator and equinox of date."""
    n = jd - J2000_JD
    mean_longitude = math.radians(280.460 + 0.9856474 * n)
    g = math.radians(357.528 + 0.9856003 * n)
    ecliptic = mean_longitude + math.radians(1.915 * math.sin(g) + 0.020 * math.sin(2 * g))
    obliquity = math.radians(23.439 - 0.0000004 * n)
    distance = (1.00014 - 0.01671 * math.cos(g) - 0.00014 * math.cos(2 * g)) * AU_KM
    return (
        distance * math.cos(ecliptic),
        distance * math.cos(obliquity) * math.sin(ecliptic),
        distance * math.sin(obliquity) * math.sin(ecliptic),
    )


def sun_elevation(observer: Observer, jd: float) -> float:
    return look_angles(observer, teme_to_ecef(sun_eci(jd), jd)).elevation


def subsolar_point(jd: float) -> tuple[float, float]:
    """Where the Sun is overhead: (latitude, longitude), geocentric."""
    x, y, z = teme_to_ecef(sun_eci(jd), jd)
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


def is_sunlit(r_teme: Vector, jd: float) -> bool:
    """Outside the Earth's (cylindrical) shadow."""
    sun = sun_eci(jd)
    norm = math.sqrt(sum(c * c for c in sun))
    s = (sun[0] / norm, sun[1] / norm, sun[2] / norm)
    along = r_teme[0] * s[0] + r_teme[1] * s[1] + r_teme[2] * s[2]
    if along >= 0:
        return True
    perp = [r_teme[i] - along * s[i] for i in range(3)]
    return math.sqrt(sum(c * c for c in perp)) > WGS84_A_KM


def solar_elevation_at(latitude: float, longitude: float, subsolar: tuple[float, float]) -> float:
    """Sun elevation (degrees) at a point, from the subsolar point (spherical Earth)."""
    lat, lon = math.radians(latitude), math.radians(longitude)
    slat, slon = math.radians(subsolar[0]), math.radians(subsolar[1])
    cos_z = math.sin(lat) * math.sin(slat) + math.cos(lat) * math.cos(slat) * math.cos(lon - slon)
    return math.degrees(math.asin(max(-1.0, min(1.0, cos_z))))
