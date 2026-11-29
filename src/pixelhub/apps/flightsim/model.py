"""Build flight progress from measured telemetry and separately labelled estimates."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from pixelhub.integrations.simbridge.feed import STALE_AFTER
from pixelhub.providers.airports import find_airport
from pixelhub.providers.geo import KM_PER_NM, distance_km

if TYPE_CHECKING:
    from pixelhub.integrations.simbridge.protocol import FlightSession, FlightTelemetry
    from pixelhub.integrations.simbridge.state import SimEvent, Stamped
    from pixelhub.providers.simbrief import SimBriefPlan
    from pixelhub.providers.vatsim import VatsimPilot
    from pixelhub.sdk.data import Freshness
    from pixelhub.sdk.mapping import LatLon

MAX_TRAIL_POINTS = 120
MIN_TRAIL_STEP_NM = 0.15
MAX_PLAUSIBLE_GS_KT = 3000
MIN_ETE_GS_KT = 30
LEVEL_FPM = 350
APPROACH_AGL_FT = 2000
MIN_TAXI_KT = 3
MIN_AIRPORT_CODE = 3
MAX_AIRPORT_CODE = 5
MINUTES_PER_HOUR = 60
LANDING_HOLD = timedelta(seconds=10)


def nm(a: LatLon, b: LatLon) -> float:
    return distance_km(*a, *b) / KM_PER_NM


def airport_code(value: str | None) -> str | None:
    if (
        value
        and MIN_AIRPORT_CODE <= len(value.strip()) <= MAX_AIRPORT_CODE
        and value.strip().isascii()
        and value.strip().isalnum()
    ):
        return value.strip().upper()
    return None


def airport_position(code: str | None) -> LatLon | None:
    known = find_airport(code) if code else None
    return (known.latitude, known.longitude) if known else None


@dataclass(slots=True)
class Track:
    origin: str | None = None
    flown_nm: float | None = None
    trail: list[LatLon] = field(default_factory=list)
    last: tuple[datetime, int, LatLon] | None = None
    complete: bool = True

    def takeoff(self, event: SimEvent) -> None:
        self.flown_nm = 0.0
        self.trail.clear()
        self.last = None
        self.complete = True
        if event.event.lat is not None and event.event.lon is not None:
            point = (event.event.lat, event.event.lon)
            self.trail.append(point)
            self.last = (event.received_at, event.seq, point)

    def sample(self, stamped: Stamped[FlightTelemetry], *, touchdown: bool = False) -> None:
        tel = stamped.value
        point = (tel.lat, tel.lon)
        if tel.gps.active_plan and tel.gps.waypoint_index in (0, 1):
            prior = airport_code(tel.gps.previous_waypoint)
            if self.origin is None and airport_position(prior) is not None:
                self.origin = prior
        if tel.sim_paused or (tel.on_ground and not touchdown):
            return
        if self.last is not None:
            at, seq, previous = self.last
            if stamped.seq == seq or stamped.received_at < at:
                return
            elapsed = stamped.received_at - at
            leg = nm(previous, point)
            max_nm = MAX_PLAUSIBLE_GS_KT * elapsed.total_seconds() / 3600
            if elapsed <= STALE_AFTER and leg <= max(0.15, max_nm):
                if self.flown_nm is not None:
                    self.flown_nm += leg
            else:
                self.complete = False
                self.trail.clear()
        self.last = (stamped.received_at, stamped.seq, point)
        if not self.trail or nm(self.trail[-1], point) >= MIN_TRAIL_STEP_NM:
            self.trail.append(point)
            del self.trail[:-MAX_TRAIL_POINTS]


@dataclass(frozen=True, slots=True)
class Landing:
    at: datetime
    fpm: float | None
    peak_g: float | None

    def on_card(self, now: datetime) -> bool:
        return self.at <= now < self.at + LANDING_HOLD


@dataclass(frozen=True, slots=True)
class Progress:
    origin: str | None
    destination: str | None
    origin_position: LatLon | None
    destination_position: LatLon | None
    route_positions: tuple[LatLon, ...]
    route_source: str | None
    flown_nm: float | None
    remaining_nm: float | None
    ete_s: float | None
    ete_source: str | None
    next_waypoint: str | None
    waypoint_nm: float | None


@dataclass(frozen=True, slots=True)
class View:
    freshness: Freshness
    source: str | None
    fetched_at: datetime | None
    telemetry: FlightTelemetry | None
    session: FlightSession | None
    online: VatsimPilot | None
    plan: SimBriefPlan | None
    progress: Progress
    trail: tuple[LatLon, ...]
    landing: Landing | None
    phase: str
    position: LatLon | None

    @property
    def callsign(self) -> str | None:
        return (self.session.atc_id if self.session else None) or (
            self.online.callsign if self.online else None
        )

    @property
    def gs(self) -> float | None:
        return (
            self.telemetry.gs_kt
            if self.telemetry
            else (self.online.groundspeed if self.online else None)
        )

    @property
    def altitude(self) -> float | None:
        if self.telemetry:
            indicated = self.telemetry.indicated_altitude_ft
            return self.telemetry.altitude_ft if indicated is None else indicated
        return self.online.altitude if self.online else None

    @property
    def heading(self) -> float | None:
        return (
            self.telemetry.heading_mag_deg
            if self.telemetry
            else (self.online.heading if self.online else None)
        )

    @property
    def map_heading(self) -> float | None:
        if self.telemetry and self.telemetry.heading_true_deg is not None:
            return self.telemetry.heading_true_deg
        return self.heading


def phase(tel: FlightTelemetry | None, landing: Landing | None, *, online: bool) -> str:  # noqa: PLR0911
    if tel is None:
        return "ONLINE" if online else "WAITING"
    if tel.sim_paused:
        return "PAUSED"
    if tel.on_ground:
        if landing is not None:
            return "LANDED"
        return "TAXI" if (tel.gs_kt or 0) >= MIN_TAXI_KT and not tel.parking_brake else "GROUND"
    if tel.vs_fpm is None:
        return "AIRBORNE"
    if tel.vs_fpm >= LEVEL_FPM:
        return "CLIMB"
    if tel.vs_fpm <= -LEVEL_FPM:
        return "APPROACH" if tel.agl_ft is not None and tel.agl_ft <= APPROACH_AGL_FT else "DESCENT"
    return "LEVEL"


def progress(
    tel: FlightTelemetry | None,
    online: VatsimPilot | None,
    plan: SimBriefPlan | None,
    track: Track,
    position: LatLon | None,
) -> Progress:
    gps = tel.gps if tel and tel.gps.active_plan else None
    filed = online.flight_plan if online else None
    gps_dest = airport_code(gps.approach_airport) if gps else None
    origin = (track.origin if tel else None) or (
        plan.origin if plan else airport_code(filed.departure) if filed else None
    )
    destination = gps_dest or (
        plan.destination if plan else airport_code(filed.arrival) if filed else None
    )
    route_source = (
        "gps"
        if gps_dest or (tel and track.origin)
        else "simbrief"
        if plan
        else "vatsim"
        if filed
        else None
    )
    use_plan = plan is not None and (origin, destination) == (plan.origin, plan.destination)
    start = (plan.origin_position if use_plan and plan else None) or airport_position(origin)
    end = (plan.destination_position if use_plan and plan else None) or airport_position(
        destination
    )
    next_waypoint = gps.next_waypoint or None if gps else None
    remaining = nm(position, end) if position is not None and end is not None else None
    intermediate = tuple(f.coordinates for f in plan.fixes) if use_plan and plan else ()
    # A remaining plan distance is only meaningful when the GPS identifies an
    # unambiguous fix in the imported navlog. Else show a direct-to estimate.
    if use_plan and plan and position is not None and end is not None and next_waypoint:
        matches = [
            i for i, fix in enumerate(plan.fixes) if fix.ident.upper() == next_waypoint.upper()
        ]
        if len(matches) == 1:
            remaining_path = (position, *intermediate[matches[0] :], end)
            remaining = sum(nm(a, b) for a, b in itertools.pairwise(remaining_path))
    route_points = tuple(point for point in (start, *intermediate, end) if point is not None)
    gs = tel.gs_kt if tel else online.groundspeed if online else None
    ete = gps.destination_ete_s if gps and gps.destination_ete_s else None
    ete_source = "gps" if ete is not None else None
    if (
        ete is None
        and remaining is not None
        and gs is not None
        and gs >= MIN_ETE_GS_KT
        and (tel is None or not (tel.on_ground or tel.sim_paused))
    ):
        ete = 3600 * remaining / gs
        ete_source = "estimate"
    return Progress(
        origin,
        destination,
        start,
        end,
        route_points,
        route_source,
        track.flown_nm if tel and track.complete else None,
        remaining,
        ete,
        ete_source,
        next_waypoint,
        gps.waypoint_distance_nm if gps else None,
    )


def number(value: float | None, *, signed: bool = False) -> str:
    if value is None:
        return "--"
    return f"{round(value):+d}" if signed else str(round(value))


def heading_text(value: float | None) -> str:
    return "--" if value is None else f"{round(value) % 360:03d}"


def ete_text(data: Progress) -> str:
    if data.ete_s is None:
        return "--"
    hours, minutes = divmod(round(data.ete_s / 60), MINUTES_PER_HOUR)
    return f"{hours}:{minutes:02d}" if hours else f"{minutes} MIN"


def source_name(view: View) -> str:
    if view.source == "vatsim":
        return "VATSIM"
    if view.source == "sim-bridge":
        return "MSFS"
    if view.plan is not None:
        return "SimBrief plan"
    return "Sim Bridge"
