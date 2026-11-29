"""Great-circle helpers on a spherical Earth (good to ~0.5 % for display distances)."""

from __future__ import annotations

import math

EARTH_RADIUS_KM = 6371.0088
"""IUGG mean Earth radius."""
KM_PER_NM = 1.852
COMPASS_POINTS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine distance between two points, kilometres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial true bearing from point 1 to point 2, degrees in [0, 360)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360.0


def destination(lat: float, lon: float, bearing: float, km: float) -> tuple[float, float]:
    """The point ``km`` along ``bearing`` (degrees true) from (lat, lon)."""
    p1, l1 = math.radians(lat), math.radians(lon)
    theta, delta = math.radians(bearing), km / EARTH_RADIUS_KM
    p2 = math.asin(
        math.sin(p1) * math.cos(delta) + math.cos(p1) * math.sin(delta) * math.cos(theta)
    )
    l2 = l1 + math.atan2(
        math.sin(theta) * math.sin(delta) * math.cos(p1),
        math.cos(delta) - math.sin(p1) * math.sin(p2),
    )
    return math.degrees(p2), (math.degrees(l2) + 540.0) % 360.0 - 180.0


def compass_point(degrees: float) -> str:
    """Nearest of the eight compass points."""
    return COMPASS_POINTS[octant(degrees)]


def octant(degrees: float) -> int:
    """0 (north) to 7 (north-west): the nearest compass point's index."""
    return round(degrees % 360.0 / 45.0) % 8
