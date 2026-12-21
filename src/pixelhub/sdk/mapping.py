"""Map maths for high-resolution pages: projections, great circles, the antimeridian,
viewport fitting and polygon clipping. Pure functions; drawing is in ``maplayer``.

Coordinates in are (latitude, longitude) in degrees; screen points out are
(x, y) pixels. Two projections:

* ``EquirectView``: equirectangular about a central meridian with a standard
  parallel (x scaled by its cosine), so mid-latitude routes keep their shape and
  great circles show their familiar arc. Longitudes are measured from the
  central meridian, so a view centred on the Pacific is continuous.
* ``AzimuthalView``: azimuthal equidistant about a centre point: distances and
  directions from the centre are true, and nothing tears at high latitudes;
  useful for polar routes and "everything within N km of home".
"""

from __future__ import annotations

import math
from collections.abc import Hashable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from pixelhub.sdk.screen import Rect
    from pixelhub.sdk.vector import Point

LatLon = tuple[float, float]
EARTH_KM = 6371.0


def wrap(delta: float) -> float:
    """A longitude difference brought into [-180, 180)."""
    return (delta + 180.0) % 360.0 - 180.0


class View(Hashable, Protocol):
    """A map projection: screen position of a latitude and longitude about ``cx``, ``cy``."""

    @property
    def cx(self) -> float: ...
    @property
    def cy(self) -> float: ...
    def xy(self, latitude: float, longitude: float) -> Point: ...


@dataclass(frozen=True, slots=True)
class EquirectView:
    lon0: float
    """Central meridian."""
    lat_ts: float
    """Standard parallel (x is scaled by its cosine)."""
    lat_c: float
    """Latitude at the screen centre."""
    scale: float
    """Pixels per degree of latitude."""
    cx: float
    cy: float

    @property
    def k(self) -> float:
        return math.cos(math.radians(self.lat_ts))

    def xy(self, latitude: float, longitude: float) -> Point:
        return self.x_of(self.lon0 + wrap(longitude - self.lon0)), self.y_of(latitude)

    def x_of(self, longitude: float) -> float:
        """x of an unwrapped longitude (continuous rings, see ``unwrap``)."""
        return self.cx + (longitude - self.lon0) * self.k * self.scale

    def y_of(self, latitude: float) -> float:
        return self.cy - (latitude - self.lat_c) * self.scale

    def latlon(self, x: float, y: float) -> LatLon:
        return self.lat_c - (y - self.cy) / self.scale, self.lon0 + (x - self.cx) / (
            self.k * self.scale
        )


@dataclass(frozen=True, slots=True)
class AzimuthalView:
    lat0: float
    lon0: float
    scale: float
    """Pixels per kilometre."""
    cx: float
    cy: float

    def xy(self, latitude: float, longitude: float) -> Point:
        p0, l0 = math.radians(self.lat0), math.radians(self.lon0)
        p, lam = math.radians(latitude), math.radians(longitude)
        cos_c = math.sin(p0) * math.sin(p) + math.cos(p0) * math.cos(p) * math.cos(lam - l0)
        c = math.acos(max(-1.0, min(1.0, cos_c)))
        k = 1.0 if c < 1e-9 else c / math.sin(c)  # noqa: PLR2004
        x = k * math.cos(p) * math.sin(lam - l0)
        y = k * (math.cos(p0) * math.sin(p) - math.sin(p0) * math.cos(p) * math.cos(lam - l0))
        return self.cx + x * EARTH_KM * self.scale, self.cy - y * EARTH_KM * self.scale

    def angle(self, latitude: float, longitude: float) -> float:
        """Angular distance (degrees) from the centre: hide what is beyond about 100."""
        return central_angle((self.lat0, self.lon0), (latitude, longitude))


# -- great circles -------------------------------------------------------------------------------


def central_angle(a: LatLon, b: LatLon) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    cos_c = math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.acos(max(-1.0, min(1.0, cos_c))))


def great_circle(a: LatLon, b: LatLon, n: int = 64) -> list[LatLon]:
    """``n`` + 1 points from ``a`` to ``b`` along the great circle (slerp)."""
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    v1 = (math.cos(la1) * math.cos(lo1), math.cos(la1) * math.sin(lo1), math.sin(la1))
    v2 = (math.cos(la2) * math.cos(lo2), math.cos(la2) * math.sin(lo2), math.sin(la2))
    omega = math.acos(max(-1.0, min(1.0, sum(p * q for p, q in zip(v1, v2, strict=True)))))
    out = []
    for i in range(n + 1):
        t = i / n
        if omega < 1e-9:  # noqa: PLR2004
            w1, w2 = 1 - t, t
        else:
            w1, w2 = (
                math.sin((1 - t) * omega) / math.sin(omega),
                math.sin(t * omega) / math.sin(omega),
            )
        x, y, z = (w1 * p + w2 * q for p, q in zip(v1, v2, strict=True))
        out.append((math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))))
    return out


def unwrap(points: Sequence[LatLon], reference: float | None = None) -> list[LatLon]:
    """Longitudes made continuous (no jumps of more than 180 between neighbours), the first
    brought within 180 of ``reference``: a path across the antimeridian stays in one piece."""
    out: list[LatLon] = []
    for lat, raw in points:
        if not out:
            lon = (reference + wrap(raw - reference)) if reference is not None else raw
        else:
            prev = out[-1][1]
            lon = prev + wrap(raw - prev)
        out.append((lat, lon))
    return out


def split_antimeridian(points: Sequence[LatLon]) -> list[list[LatLon]]:
    """A path in -180..180 longitudes cut where it crosses the antimeridian (for maps of the
    whole world), with the crossing point added to both pieces."""
    runs: list[list[LatLon]] = [[]]
    for lat, lon in points:
        run = runs[-1]
        if run and abs(lon - run[-1][1]) > 180:  # noqa: PLR2004
            plat, plon = run[-1]
            edge = 180.0 if plon > 0 else -180.0
            span = (lon + 360.0 if plon > 0 else lon - 360.0) - plon
            f = (edge - plon) / span if span else 0.0
            mid = plat + (lat - plat) * f
            run.append((mid, edge))
            runs.append([(mid, -edge)])
        runs[-1].append((lat, lon))
    return [r for r in runs if len(r) > 1]


# -- fitting and clipping ----------------------------------------------------------------------


def fit_equirect(
    points: Sequence[LatLon], rect: Rect, *, pad: float, min_span: float = 10.0
) -> EquirectView:
    """The equirectangular view that shows ``points`` inside ``rect`` with ``pad`` pixels
    to spare and at least ``min_span`` degrees of latitude (the aspect is kept)."""
    lats = [p[0] for p in points]
    x0 = points[0][1]
    lons = [lon for _, lon in unwrap(points, x0)]
    lon0 = (min(lons) + max(lons)) / 2
    lat_ts = max(-60.0, min(60.0, (min(lats) + max(lats)) / 2))
    k = math.cos(math.radians(lat_ts))
    span_y = max(max(lats) - min(lats), min_span)
    span_x = max((max(lons) - min(lons)) * k, min_span * 0.5)
    scale = min((rect.width - 2 * pad) / span_x, (rect.height - 2 * pad) / span_y)
    lat_c = (min(lats) + max(lats)) / 2
    return EquirectView(
        wrap(lon0), lat_ts, lat_c, scale, rect.x + rect.width / 2, rect.y + rect.height / 2
    )


def fit_azimuthal(
    points: Sequence[LatLon], rect: Rect, *, pad: float, centre: LatLon | None = None
) -> AzimuthalView:
    """The azimuthal equidistant view about ``centre`` (default: the middle of the first
    and last point's great circle) that shows ``points`` inside ``rect``."""
    c = centre or great_circle(points[0], points[-1], 2)[1]
    probe = AzimuthalView(c[0], c[1], 1.0, 0.0, 0.0)
    xy = [probe.xy(*p) for p in points]
    half_w = max(1.0, *(abs(x) for x, _ in xy))
    half_h = max(1.0, *(abs(y) for _, y in xy))
    scale = min((rect.width / 2 - pad) / half_w, (rect.height / 2 - pad) / half_h)
    return AzimuthalView(c[0], c[1], scale, rect.x + rect.width / 2, rect.y + rect.height / 2)


def clip_polygon(points: Sequence[Point], box: tuple[float, float, float, float]) -> list[Point]:
    """Sutherland-Hodgman: ``points`` (a closed ring) clipped to ``box`` (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = box
    out = list(points)
    edges: tuple[tuple[Callable[[Point], bool], Callable[[Point, Point], Point]], ...] = (
        (lambda p: p[0] >= x0, lambda a, b: _at_x(a, b, x0)),
        (lambda p: p[0] <= x1, lambda a, b: _at_x(a, b, x1)),
        (lambda p: p[1] >= y0, lambda a, b: _at_y(a, b, y0)),
        (lambda p: p[1] <= y1, lambda a, b: _at_y(a, b, y1)),
    )
    for inside, cross in edges:
        if not out:
            break
        src, out = out, []
        prev = src[-1]
        for cur in src:
            if inside(cur):
                if not inside(prev):
                    out.append(cross(prev, cur))
                out.append(cur)
            elif inside(prev):
                out.append(cross(prev, cur))
            prev = cur
    return out


def _at_x(a: Point, b: Point, x: float) -> Point:
    t = (x - a[0]) / (b[0] - a[0])
    return x, a[1] + (b[1] - a[1]) * t


def _at_y(a: Point, b: Point, y: float) -> Point:
    t = (y - a[1]) / (b[1] - a[1])
    return a[0] + (b[0] - a[0]) * t, y
