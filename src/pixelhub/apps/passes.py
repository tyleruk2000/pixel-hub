"""Satellite positions (SGP4) and pass prediction for one observer.

``sgp4`` (pure Python, with a C accelerator where its wheel has one) is imported
lazily, so PixelHub starts without it until a satellite app runs. Searches are
bounded: a coarse scan whose step grows with how far below the horizon the
satellite is, then bisection to one second for rise and set and a golden-section
search for the highest point. Everything runs in ``update()``, off the render path.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from pixelhub.apps.orbit import (
    CIVIL_TWILIGHT,
    Look,
    Observer,
    Vector,
    ecef_to_geodetic,
    is_sunlit,
    julian_date,
    look_angles,
    sun_elevation,
    teme_to_ecef,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.providers.celestrak import Elements

SGP4_EPOCH = datetime(1949, 12, 31, tzinfo=UTC)
MIN_STEP_S = 30.0
MAX_STEP_S = 600.0
MAX_ELEVATION_RATE = 6.0 / 60.0
"""Degrees per second: faster than any LEO satellite's elevation changes below the
horizon, so the scan can skip ahead safely."""
VISIBLE_MIN_ELEVATION = 5.0
TRACK_POINTS = 24


class PropagationError(RuntimeError):
    """SGP4 could not propagate (decayed orbit, nonsense elements)."""


class Orbit:
    """A satellite's SGP4 state, built from CelesTrak OMM elements."""

    def __init__(self, elements: Elements) -> None:
        from sgp4.api import WGS72, Satrec  # type: ignore[import-untyped]  # noqa: PLC0415

        self.elements = elements
        e = elements
        self._sat: Any = Satrec()
        self._sat.sgp4init(
            WGS72,
            "i",
            e.norad_id if e.norad_id < 100000 else 0,  # noqa: PLR2004 - five-digit field
            (e.epoch - SGP4_EPOCH).total_seconds() / 86400.0,
            e.bstar,
            e.mean_motion_dot / (1036800.0 / math.pi),  # rev/day^2 -> rad/min^2 (as sgp4.omm)
            e.mean_motion_ddot / (2985984000.0 / 2.0 / math.pi),
            e.eccentricity,
            math.radians(e.arg_pericenter),
            math.radians(e.inclination),
            math.radians(e.mean_anomaly),
            e.mean_motion / 720.0 * math.pi,  # rev/day -> rad/min
            math.radians(e.raan),
        )

    def teme(self, at: datetime) -> Vector:
        jd = julian_date(at)
        whole = math.floor(jd)
        error, r, _v = self._sat.sgp4(whole, jd - whole)
        if error:
            raise PropagationError(f"SGP4 error {error} for {self.elements.name}")
        return (float(r[0]), float(r[1]), float(r[2]))

    def subpoint(self, at: datetime) -> tuple[float, float, float]:
        """(latitude, longitude, altitude km) under the satellite."""
        return ecef_to_geodetic(teme_to_ecef(self.teme(at), julian_date(at)))

    def look(self, observer: Observer, at: datetime) -> Look:
        return look_angles(observer, teme_to_ecef(self.teme(at), julian_date(at)))


@dataclass(frozen=True, slots=True)
class SkyPoint:
    at: datetime
    azimuth: float
    elevation: float
    sunlit: bool


@dataclass(frozen=True, slots=True)
class Pass:
    norad_id: int
    rise: datetime
    rise_azimuth: float
    peak: datetime
    max_elevation: float
    set: datetime
    set_azimuth: float
    visible: bool
    """Sunlit while the observer is in darkness, at least 5 degrees up."""
    track: tuple[SkyPoint, ...]

    def where(self, at: datetime) -> SkyPoint | None:
        """Interpolated azimuth and elevation during the pass (None outside it)."""
        points = self.track
        if not points or not points[0].at <= at <= points[-1].at:
            return None
        for a, b in itertools.pairwise(points):
            if a.at <= at <= b.at:
                span = (b.at - a.at).total_seconds() or 1.0
                f = (at - a.at).total_seconds() / span
                turn = (b.azimuth - a.azimuth + 540.0) % 360.0 - 180.0
                return SkyPoint(
                    at,
                    (a.azimuth + f * turn) % 360.0,
                    a.elevation + f * (b.elevation - a.elevation),
                    a.sunlit,
                )
        return points[-1]


def _bisect(
    elevation: Callable[[datetime], float], lo: datetime, hi: datetime, *, rising: bool
) -> datetime:
    """The horizon crossing between ``lo`` and ``hi`` to one second."""
    while (hi - lo).total_seconds() > 1.0:
        mid = lo + (hi - lo) / 2
        if (elevation(mid) >= 0) == rising:
            hi = mid
        else:
            lo = mid
    return hi if rising else lo


def _peak(elevation: Callable[[datetime], float], lo: datetime, hi: datetime) -> datetime:
    """Golden-section search for the highest point (elevation is unimodal in a pass)."""
    ratio = (math.sqrt(5) - 1) / 2
    a, b = lo, hi
    while (b - a).total_seconds() > 1.0:
        c = b - (b - a) * ratio
        d = a + (b - a) * ratio
        if elevation(c) >= elevation(d):
            b = d
        else:
            a = c
    return a + (b - a) / 2


def find_passes(
    orbit: Orbit,
    observer: Observer,
    start: datetime,
    end: datetime,
    *,
    min_elevation: float = 0.0,
    limit: int = 12,
) -> list[Pass]:
    """Passes (rise to set, horizon 0 degrees) in [start, end] peaking at or above
    ``min_elevation``. A pass in progress at ``start`` is included from its rise."""

    def elevation(at: datetime) -> float:
        return orbit.look(observer, at).elevation

    passes: list[Pass] = []
    t = start
    el = elevation(t)
    if el >= 0:  # in a pass already: find where it began
        t = _bisect(elevation, start - timedelta(minutes=30), start, rising=True)
        t -= timedelta(seconds=1)
        el = elevation(t)
    while t < end and len(passes) < limit:
        step = MIN_STEP_S if el > -5 else min(MAX_STEP_S, -el / MAX_ELEVATION_RATE * 0.8)  # noqa: PLR2004
        step = max(MIN_STEP_S, step)
        nxt = t + timedelta(seconds=step)
        nel = elevation(nxt)
        if el < 0 <= nel:
            rise = _bisect(elevation, t, nxt, rising=True)
            fall = rise
            while elevation(fall) >= 0:
                fall += timedelta(seconds=MIN_STEP_S)
            set_ = _bisect(elevation, fall - timedelta(seconds=MIN_STEP_S), fall, rising=False)
            found = _describe(orbit, observer, rise, set_)
            if found.max_elevation >= min_elevation:
                passes.append(found)
            nxt = set_ + timedelta(seconds=1)
            nel = elevation(nxt)
        t, el = nxt, nel
    return passes


def _describe(orbit: Orbit, observer: Observer, rise: datetime, set_: datetime) -> Pass:
    peak = _peak(lambda at: orbit.look(observer, at).elevation, rise, set_)
    duration = (set_ - rise).total_seconds()
    track = []
    visible = False
    for i in range(TRACK_POINTS + 1):
        at = rise + timedelta(seconds=duration * i / TRACK_POINTS)
        look = orbit.look(observer, at)
        jd = julian_date(at)
        lit = is_sunlit(orbit.teme(at), jd)
        track.append(SkyPoint(at, look.azimuth, look.elevation, lit))
        if lit and look.elevation >= VISIBLE_MIN_ELEVATION:
            visible = visible or sun_elevation(observer, jd) < CIVIL_TWILIGHT
    top = orbit.look(observer, peak)
    return Pass(
        norad_id=orbit.elements.norad_id,
        rise=rise,
        rise_azimuth=track[0].azimuth,
        peak=peak,
        max_elevation=top.elevation,
        set=set_,
        set_azimuth=track[-1].azimuth,
        visible=visible,
        track=tuple(track),
    )


@dataclass(frozen=True, slots=True)
class TrackPoint:
    at: datetime
    latitude: float
    longitude: float
    altitude_km: float


def ground_track(orbit: Orbit, start: datetime, end: datetime, step: timedelta) -> list[TrackPoint]:
    """The point under the satellite every ``step`` from ``start`` to ``end``."""
    points = []
    at = start
    while at <= end:
        points.append(TrackPoint(at, *orbit.subpoint(at)))
        at += step
    return points


def position_at(track: tuple[TrackPoint, ...], at: datetime) -> TrackPoint | None:
    """Linear interpolation along a ground track (longitude across the date line)."""
    for a, b in itertools.pairwise(track):
        if a.at <= at <= b.at:
            f = (at - a.at).total_seconds() / ((b.at - a.at).total_seconds() or 1.0)
            dlon = (b.longitude - a.longitude + 540.0) % 360.0 - 180.0
            return TrackPoint(
                at,
                a.latitude + f * (b.latitude - a.latitude),
                (a.longitude + f * dlon + 540.0) % 360.0 - 180.0,
                a.altitude_km + f * (b.altitude_km - a.altitude_km),
            )
    return None
