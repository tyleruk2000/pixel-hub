"""Track a flight: follow named flights anywhere (not only overhead) and say, honestly,
where they are and when they should land.

Everything comes from what adsb.lol reported (``providers.adsb_track``) and the
route (looked up, or given by the owner). The only estimate is the time to
touchdown: remaining great-circle distance over the current ground speed plus a
fixed approach allowance, always marked EST and only while the aircraft is
airborne, recently seen and at a plausible speed. "Early" or "late" needs the
scheduled arrival the owner typed in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.providers.adsb_routes import Airport, Route
from pixelhub.providers.adsb_track import Ident, TrackedFlightProvider, parse_ident
from pixelhub.providers.airports import airports_near, find_airport
from pixelhub.providers.geo import KM_PER_NM, distance_km

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.providers.adsb import Aircraft, Traffic
    from pixelhub.sdk import AppContext, DataSubscription, Preferences

    Emit = Callable[[str, str, str, str], None]
    """``(kind, key, title, detail)``: raise an event once per key."""

APPROACH_MIN = 8.0
"""Minutes added for the descent, approach and landing roll."""
MIN_SPEED_KT, MAX_SPEED_KT = 120.0, 700.0
SEEN_RECENTLY = timedelta(minutes=15)
"""An estimate is only made from a position at most this old."""
NEAR_KM = 80.0
LANDED_NEAR_KM = 30.0
ON_TIME_MIN = 5
Phase = Literal["unknown", "ground", "airborne", "landed", "lost"]
_HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_AIRPORT_WORDS = re.compile(r"\b(?:INTERNATIONAL|INTL|AIRPORT|AIRFIELD|AERODROME|AIR BASE)\b", re.I)


class TrackedFlight(BaseModel):
    """One flight to follow (the aircraft app's ``tracked`` list)."""

    model_config = ConfigDict(extra="forbid")

    flight: str = Field(
        min_length=2,
        max_length=24,
        description="Flight number (BA118), ICAO callsign (BAW118), registration (G-YMMH) or "
        "ICAO address (hex:4ca1d3). Flight numbers become callsigns through PixelHub's "
        "airline table; some airlines fly under callsigns that do not match their flight "
        "numbers, so give the callsign if the flight is not found.",
    )
    label: str | None = Field(default=None, max_length=16, description='Who is on it, e.g. "Papa".')
    verb: Literal["lands", "arrives"] = "lands"
    origin: str | None = Field(
        default=None, description="IATA or ICAO code; empty: from the route lookup."
    )
    destination: str | None = Field(
        default=None, description="IATA or ICAO code; empty: from the route lookup."
    )
    departs: str | None = Field(
        default=None, description="Scheduled departure HH:MM in your time zone."
    )
    arrives: str | None = Field(
        default=None, description="Scheduled arrival HH:MM in your time zone."
    )

    @field_validator("flight")
    @classmethod
    def _flight(cls, value: str) -> str:
        parse_ident(value)
        return value.strip()

    @field_validator("origin", "destination")
    @classmethod
    def _airport(cls, value: str | None) -> str | None:
        code = (value or "").strip().upper() or None
        if code is not None and find_airport(code) is None:
            raise ValueError(f"{code} is not in the airport table (large and medium airports)")
        return code

    @field_validator("departs", "arrives")
    @classmethod
    def _time(cls, value: str | None) -> str | None:
        text = (value or "").strip() or None
        if text is not None and not _HHMM.fullmatch(text):
            raise ValueError("give a time as HH:MM")
        return text

    @property
    def ident(self) -> Ident:
        return parse_ident(self.flight)

    @property
    def name(self) -> str:
        return self.label or " ".join(self.flight.upper().split())

    def manual_route(self) -> tuple[str, str] | None:
        return (self.origin, self.destination) if self.origin and self.destination else None


def given_route(flight: TrackedFlight) -> Route | None:
    """The route the owner typed in (origin and destination), if both are known."""
    codes = flight.manual_route()
    if codes is None:
        return None
    o, d = to_airport(codes[0]), to_airport(codes[1])
    return Route(callsign="", origin=o, destination=d) if o and d else None


def to_airport(code: str) -> Airport | None:
    info = find_airport(code)
    if info is None:
        return None
    return Airport(
        icao=info.icao,
        iata=info.iata,
        name=info.name,
        city=info.city,
        latitude=info.latitude,
        longitude=info.longitude,
    )


@dataclass(slots=True)
class Tracker:
    """What has been observed of one tracked flight (kept by the app between frames)."""

    last: Aircraft | None = None
    seen_at: datetime | None = None
    route: Route | None = None
    departed_at: datetime | None = None
    landed_at: datetime | None = None
    was_airborne: bool = False
    seen_on_ground: bool = False
    fired: set[str] = field(default_factory=set)

    def observe(self, traffic: Traffic, at: datetime, manual: Route | None) -> list[str]:
        """Take one answer; return the events it caused (``departed``, ``landed``)."""
        events: list[str] = []
        plane = traffic.aircraft[0] if traffic.aircraft else None
        route = manual or (traffic.route(plane.callsign) if plane else None) or self.route
        self.route = route
        if plane is None:
            return events
        seen = at - timedelta(seconds=plane.seen_s or 0)
        if self.seen_at is not None and seen <= self.seen_at:
            return events
        self.last, self.seen_at = plane, seen
        if not plane.on_ground:
            if self.seen_on_ground and not self.was_airborne:  # we saw it leave the ground
                self.departed_at = seen
                events.append("departed")
            self.was_airborne = True
            self.seen_on_ground = False
            self.landed_at = None
        else:
            self.seen_on_ground = True
        if plane.on_ground and (
            self.was_airborne
            or (route is not None and _near(plane, route.destination, LANDED_NEAR_KM))
        ):
            if self.landed_at is None:
                self.landed_at = seen
                events.append("landed")
            self.was_airborne = False
        return events


def _near(a: Aircraft, airport: Airport, km: float) -> bool:
    return distance_km(a.latitude, a.longitude, airport.latitude, airport.longitude) <= km


@dataclass(frozen=True, slots=True)
class Status:
    """A tracked flight as the page shows it (computed per frame)."""

    flight: TrackedFlight
    phase: Phase
    aircraft: Aircraft | None
    seen_at: datetime | None
    route: Route | None
    flown_km: float | None
    left_km: float | None
    eta: datetime | None
    """Estimated touchdown (only when it can be estimated honestly)."""
    delay_min: int | None
    """Estimated minus scheduled arrival: negative is early (needs ``arrives``)."""
    departs: datetime | None
    """Scheduled departure (``departs``), while it has not departed."""
    near: str | None
    landed_at: datetime | None
    departed_at: datetime | None


def eta_minutes(left_km: float, speed_kt: float | None) -> float | None:
    """Minutes to touchdown: distance over ground speed plus the approach allowance."""
    if speed_kt is None or not MIN_SPEED_KT <= speed_kt <= MAX_SPEED_KT:
        return None
    return left_km / (speed_kt * KM_PER_NM) * 60.0 + APPROACH_MIN


def scheduled(text: str | None, around: datetime, preferences: Preferences) -> datetime | None:
    """``HH:MM`` in the owner's zone, on the day that puts it nearest ``around``."""
    if not text:
        return None
    match = _HHMM.fullmatch(text)
    if match is None:
        return None
    local = preferences.localize(around)
    base = datetime.combine(local.date(), time(int(match[1]), int(match[2])), tzinfo=local.tzinfo)
    options = [base + timedelta(days=d) for d in (-1, 0, 1)]
    return min(options, key=lambda t: abs((t - local).total_seconds()))


def near_text(a: Aircraft) -> str | None:
    found = airports_near(a.latitude, a.longitude, NEAR_KM)
    if not found:
        return None
    name = " ".join(_AIRPORT_WORDS.sub("", found[0].name).replace("-", " ").split())
    return f"near {name or found[0].code}"


def status(
    flight: TrackedFlight, tracker: Tracker, now: datetime, preferences: Preferences
) -> Status:
    a, route = tracker.last, tracker.route or given_route(flight)
    phase: Phase = "unknown"
    if tracker.landed_at is not None:
        phase = "landed"
    elif a is not None and tracker.seen_at is not None:
        if now - tracker.seen_at > SEEN_RECENTLY:
            phase = "lost"
        else:
            phase = "ground" if a.on_ground else "airborne"
    flown = left = None
    if a is not None and route is not None:
        o, d = route.origin, route.destination
        flown = distance_km(o.latitude, o.longitude, a.latitude, a.longitude)
        left = (
            0.0
            if phase == "landed"
            else distance_km(a.latitude, a.longitude, d.latitude, d.longitude)
        )
    eta = None
    if phase == "airborne" and a is not None and left is not None and tracker.seen_at is not None:
        minutes = eta_minutes(left, a.ground_speed_kt)
        if minutes is not None:
            eta = tracker.seen_at + timedelta(minutes=minutes)
    due = scheduled(flight.arrives, eta or now, preferences)
    delay = None if eta is None or due is None else round((eta - due).total_seconds() / 60)
    departs = None
    if tracker.departed_at is None and phase in {"unknown", "ground"}:
        departs = scheduled(flight.departs, now, preferences)
    near = near_text(a) if a is not None and phase in {"airborne", "lost"} else None
    return Status(
        flight,
        phase,
        a,
        tracker.seen_at,
        route,
        flown,
        left,
        eta,
        delay,
        departs,
        near,
        tracker.landed_at,
        tracker.departed_at,
    )


@dataclass(slots=True)
class Track:
    flight: TrackedFlight
    sub: DataSubscription[Traffic]
    tracker: Tracker = field(default_factory=Tracker)


class TrackSet:
    """The tracked flights of one app: subscriptions, observations, events, statuses."""

    def __init__(
        self, flights: list[TrackedFlight], *, keep_landed: timedelta, landing_soon: timedelta
    ) -> None:
        self.flights = flights
        self.keep_landed = keep_landed
        self.landing_soon = landing_soon
        self.tracks: list[Track] = []

    def start(self, ctx: AppContext, *, api_key: str | None, poll: timedelta, routes: bool) -> None:
        for f in self.flights:
            provider = TrackedFlightProvider(
                f.ident, api_key=api_key, poll=poll, routes=routes, simulated_route=f.manual_route()
            )
            self.tracks.append(Track(f, ctx.subscribe(provider)))

    def stop(self) -> None:
        for t in self.tracks:
            t.sub.close()
        self.tracks = []

    def update(self, now: datetime, preferences: Preferences, emit: Emit) -> None:
        """Take new answers and raise ``aircraft.tracked_*`` events from what was observed."""
        for t in self.tracks:
            snap = t.sub.snapshot
            if snap is None:
                continue
            manual = given_route(t.flight)
            name = t.flight.name
            key = f"track:{t.flight.flight}"
            for event in t.tracker.observe(snap.value, snap.fetched_at, manual):
                if event == "departed":
                    emit(
                        "aircraft.tracked_departed",
                        f"{key}:dep",
                        f"{name} has departed",
                        t.flight.flight,
                    )
                    t.tracker.fired.discard("soon")
                else:
                    emit(
                        "aircraft.tracked_landed",
                        f"{key}:land",
                        f"{name} has landed",
                        t.flight.flight,
                    )
            st = status(t.flight, t.tracker, now, preferences)
            if (
                st.eta is not None
                and st.eta - now <= self.landing_soon
                and "soon" not in t.tracker.fired
            ):
                t.tracker.fired.add("soon")
                minutes = max(1, round((st.eta - now).total_seconds() / 60))
                emit(
                    "aircraft.tracked_landing_soon",
                    f"{key}:soon",
                    f"{name} {t.flight.verb} in ~{minutes} min",
                    f"{t.flight.flight} EST",
                )

    def statuses(self, now: datetime, preferences: Preferences) -> list[tuple[Track, Status]]:
        """Flights worth showing: not landed longer ago than ``keep_landed``; airborne first."""
        out = []
        for t in self.tracks:
            st = status(t.flight, t.tracker, now, preferences)
            if st.landed_at is not None and now - st.landed_at > self.keep_landed:
                continue
            out.append((t, st))
        order = {"airborne": 0, "lost": 1, "ground": 2, "landed": 3, "unknown": 4}
        return sorted(out, key=lambda pair: order[pair[1].phase])
