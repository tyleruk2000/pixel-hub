"""Live traffic at one airport, from ADS-B positions: who is arriving, who has just left.

Pure functions of a ``Traffic`` value, shared by the airport board's ``render``,
``update`` and ``state``. Nothing here is a schedule: ADS-B gives position, height,
speed and track, so arrival and departure are inferred from geometry, and the time
to touchdown is an estimate (distance over ground speed), always labelled ``EST``.

Classification, per airborne aircraft within the watched radius:

* **Arriving**: tracking within 60 deg of the field, below the altitude gate, not
  climbing, and either descending or already low. Phase by distance and height:
  ``FINAL`` (within 10 nm, below 3 500 ft above the field, lined up within 20 deg),
  ``APPROACH`` (within 25 nm, below 8 000 ft), else ``INBOUND``.
* **Departing** (``CLIMBING``): moving away within 60 deg of the outbound bearing,
  climbing at least 300 ft/min, and no higher than a climb-out from this field could
  be (2 000 ft + 600 ft per nm).
* **On ground**: reported on the ground within 4 km of the field.

Nearby airports compete for each aircraft: an arrival belongs to the field whose
approach line (cross-track distance plus distance from a 3 deg glide path) fits it
best, so New York's three airports do not claim each other's traffic.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum

from pixelhub.providers.adsb import Aircraft, Traffic
from pixelhub.providers.adsb_routes import Route
from pixelhub.providers.airlines import airline_for
from pixelhub.providers.airports import AirportInfo
from pixelhub.providers.geo import EARTH_RADIUS_KM, KM_PER_NM, bearing_deg, distance_km

GROUND_KM = 4.0
"""Aircraft on the ground this close to the field count as at the airport."""
MIN_SPEED_KT = 40.0
TOWARD_DEG = 60.0
CLIMB_FPM = 300
DESCENT_FPM = -200
LOW_FT = 4000
"""Below this height a level aircraft heading for the field counts as arriving."""
FINAL_NM, FINAL_FT, FINAL_DEG = 10.0, 3500, 20.0
APPROACH_NM, APPROACH_FT = 25.0, 8000
GLIDE_FT_PER_NM = 318.0
"""A 3 deg glide path."""
CLIMB_BASE_FT, CLIMB_FT_PER_NM = 2000.0, 600.0
RUNWAY_DEG = 15.0
"""An aircraft within this of a runway's heading is lined up with it."""
DEPARTURE_RUNWAY_NM = 8.0


class Phase(StrEnum):
    FINAL = "FINAL"
    APPROACH = "APPROACH"
    INBOUND = "INBOUND"
    CLIMBING = "CLIMBING"


@dataclass(frozen=True, slots=True)
class Movement:
    """One aircraft arriving at or departing from the field."""

    aircraft: Aircraft
    phase: Phase
    distance_km: float
    height_ft: int
    """Above the field's elevation."""
    eta_min: float | None
    """Estimated minutes to touchdown (arrivals only): distance over ground speed."""
    airline: str | None
    route: Route | None
    runway: str | None
    """The runway end it is lined up with, when it is."""

    @property
    def label(self) -> str:
        a = self.aircraft
        return a.callsign or a.registration or a.hex.upper()

    @property
    def arriving(self) -> bool:
        return self.phase is not Phase.CLIMBING


@dataclass(frozen=True, slots=True)
class Board:
    arrivals: tuple[Movement, ...]
    """Soonest first (by estimated time, else distance)."""
    departures: tuple[Movement, ...]
    """Nearest the field first."""
    on_ground: tuple[Aircraft, ...]
    landing_runway: str | None
    """Runway in use for arrivals, inferred from aircraft on final (an estimate)."""
    departure_runway: str | None


def angle_between(a: float, b: float) -> float:
    """Smallest difference between two bearings, 0-180 deg."""
    return abs((a - b + 180.0) % 360.0 - 180.0)


def eta_minutes(distance_km: float, ground_speed_kt: float | None) -> float | None:
    """Minutes to cover ``distance_km`` at ``ground_speed_kt`` (None when too slow to say)."""
    if ground_speed_kt is None or ground_speed_kt < MIN_SPEED_KT:
        return None
    return distance_km / (ground_speed_kt * KM_PER_NM) * 60.0


def cross_track_km(lat: float, lon: float, track: float, target: AirportInfo) -> float:
    """How far ``target`` lies off the great circle along ``track`` from (lat, lon)."""
    d = distance_km(lat, lon, target.latitude, target.longitude) / EARTH_RADIUS_KM
    theta = math.radians(bearing_deg(lat, lon, target.latitude, target.longitude) - track)
    return abs(math.asin(max(-1.0, min(1.0, math.sin(d) * math.sin(theta))))) * EARTH_RADIUS_KM


def _height(a: Aircraft, field: AirportInfo) -> int | None:
    if a.altitude_ft is None:
        return None
    return a.altitude_ft - (field.elevation_ft or 0)


def _arrival_fit(a: Aircraft, field: AirportInfo) -> float | None:
    """How well ``a`` fits an approach to ``field`` (lower is better), None if it does not."""
    height = _height(a, field)
    if a.track_deg is None or height is None:
        return None
    toward = bearing_deg(a.latitude, a.longitude, field.latitude, field.longitude)
    if angle_between(a.track_deg, toward) > TOWARD_DEG:
        return None
    nm = distance_km(a.latitude, a.longitude, field.latitude, field.longitude) / KM_PER_NM
    glide_error_ft = abs(height - GLIDE_FT_PER_NM * nm)
    return cross_track_km(a.latitude, a.longitude, a.track_deg, field) + glide_error_ft / 1000.0


def _departure_fit(a: Aircraft, field: AirportInfo) -> float | None:
    height = _height(a, field)
    if a.track_deg is None or height is None:
        return None
    outbound = bearing_deg(field.latitude, field.longitude, a.latitude, a.longitude)
    if angle_between(a.track_deg, outbound) > TOWARD_DEG:
        return None
    nm = distance_km(a.latitude, a.longitude, field.latitude, field.longitude) / KM_PER_NM
    ceiling = CLIMB_BASE_FT + CLIMB_FT_PER_NM * nm
    if height > ceiling:
        return None
    back = (a.track_deg + 180.0) % 360.0
    return cross_track_km(a.latitude, a.longitude, back, field)


def _best(fits: list[float | None]) -> bool:
    """True when the first entry (the board's field) fits at least as well as the rest."""
    mine = fits[0]
    return mine is not None and all(f is None or mine <= f for f in fits[1:])


def lined_up(field: AirportInfo, track: float) -> str | None:
    """The runway end a track lines up with; just the number when parallels match."""
    matches = []
    for runway in field.runways:
        end, off = runway.end_for(track)
        if off <= RUNWAY_DEG:
            matches.append(end)
    if not matches:
        return None
    if len(matches) == 1:
        return matches[0]
    numbers = {m.rstrip("LRC") for m in matches}
    return numbers.pop() if len(numbers) == 1 else None


def _phase(nm: float, height: int, aligned: bool) -> Phase:  # noqa: FBT001
    if nm <= FINAL_NM and height <= FINAL_FT and aligned:
        return Phase.FINAL
    if nm <= APPROACH_NM and height <= APPROACH_FT:
        return Phase.APPROACH
    return Phase.INBOUND


def _movement(a: Aircraft, field: AirportInfo, traffic: Traffic, *, arriving: bool) -> Movement:
    track = a.track_deg or 0.0
    km = distance_km(field.latitude, field.longitude, a.latitude, a.longitude)
    height = _height(a, field) or 0
    route = traffic.route(a.callsign)
    if arriving:
        runway = lined_up(field, track) if km / KM_PER_NM <= FINAL_NM else None
        toward = bearing_deg(a.latitude, a.longitude, field.latitude, field.longitude)
        aligned = runway is not None or angle_between(track, toward) <= FINAL_DEG
        phase = _phase(km / KM_PER_NM, height, aligned)
        if phase is not Phase.FINAL:
            runway = None
        eta = eta_minutes(km, a.ground_speed_kt)
    else:
        near = km / KM_PER_NM <= DEPARTURE_RUNWAY_NM
        runway = lined_up(field, track) if near else None
        phase, eta = Phase.CLIMBING, None
    return Movement(
        aircraft=a,
        phase=phase,
        distance_km=km,
        height_ft=height,
        eta_min=eta,
        airline=airline_for(a.callsign) or (route.airline if route else None),
        route=route,
        runway=runway,
    )


def _common(runways: list[str | None]) -> str | None:
    counts = Counter(r for r in runways if r)
    return counts.most_common(1)[0][0] if counts else None


def classify(
    traffic: Traffic,
    field: AirportInfo,
    radius_km: float,
    max_height_ft: int,
    neighbours: tuple[AirportInfo, ...] = (),
) -> Board:
    """Split ``traffic`` into arrivals, departures and aircraft on the ground at ``field``.

    ``neighbours`` are other airports nearby that may claim an aircraft instead.
    """
    others = [n for n in neighbours if n.icao != field.icao]
    arrivals: list[Movement] = []
    departures: list[Movement] = []
    ground: list[Aircraft] = []
    for a in traffic.aircraft:
        km = distance_km(field.latitude, field.longitude, a.latitude, a.longitude)
        if a.on_ground:
            if km <= GROUND_KM:
                ground.append(a)
            continue
        height = _height(a, field)
        speed = a.ground_speed_kt or 0.0
        if km > radius_km or height is None or speed < MIN_SPEED_KT or a.track_deg is None:
            continue
        rate = a.vertical_rate_fpm or 0
        if (
            rate < CLIMB_FPM
            and height <= max_height_ft
            and (rate <= DESCENT_FPM or height <= LOW_FT)
        ):
            if _best([_arrival_fit(a, f) for f in (field, *others)]):
                arrivals.append(_movement(a, field, traffic, arriving=True))
        elif rate >= CLIMB_FPM and _best([_departure_fit(a, f) for f in (field, *others)]):
            departures.append(_movement(a, field, traffic, arriving=False))
    arrivals.sort(key=lambda m: (m.eta_min if m.eta_min is not None else 1e9, m.distance_km))
    departures.sort(key=lambda m: m.distance_km)
    ground.sort(key=lambda a: a.hex)
    return Board(
        arrivals=tuple(arrivals),
        departures=tuple(departures),
        on_ground=tuple(ground),
        landing_runway=_common([m.runway for m in arrivals if m.phase is Phase.FINAL]),
        departure_runway=_common([m.runway for m in departures]),
    )
