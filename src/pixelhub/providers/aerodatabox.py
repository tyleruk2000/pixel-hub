"""Airport departures and arrivals (FIDS) from AeroDataBox: **requires an API key**.

``GET {gateway}/flights/airports/icao/{ICAO}?offsetMinutes&durationMinutes&direction=Both``
returns ``{"departures": [...], "arrivals": [...]}``. Each flight has ``number``
(``"BA 117"``), ``callSign``, ``status`` (``Expected``, ``CheckIn``, ``Boarding``,
``GateClosed``, ``Departed``, ``Delayed``, ``EnRoute``, ``Approaching``,
``Arrived``, ``Canceled``, ``CanceledUncertain``, ``Diverted``, ``Unknown``),
``codeshareStatus`` and ``movement`` with the other airport, ``scheduledTime``,
``revisedTime``, ``runwayTime`` (each ``{"utc", "local"}``), ``terminal``, ``gate``
and ``runway``. FIDS is a "Tier 2" endpoint: 2 API units per call; one call serves
both directions. Free plans are for non-commercial use and require attribution.
Implemented from AeroDataBox's published OpenAPI document (v1.15) and tested with
documented-shape payloads only: **not verified against the real service**. See
docs/data-sources.md.
"""

from __future__ import annotations

import hashlib
from collections.abc import Hashable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict

from pixelhub.providers.base import Provider, get_json

if TYPE_CHECKING:
    import httpx

    from pixelhub.providers.airports import AirportInfo

Gateway = Literal["rapidapi", "apimarket", "direct"]
GATEWAYS: dict[Gateway, str] = {
    "rapidapi": "https://aerodatabox.p.rapidapi.com",
    "apimarket": "https://prod.api.market/api/v1/aedbx/aerodatabox",
    "direct": "https://api.aerodatabox.com",
}
RAPIDAPI_HOST = "aerodatabox.p.rapidapi.com"
FIDS_PATH = "/flights/airports/icao/{icao}"
ATTRIBUTION = "Flight schedules from AeroDataBox (API key required)"
ATTRIBUTION_URL = "https://aerodatabox.com/"
UNITS_PER_CALL = 2
"""FIDS is a Tier 2 endpoint."""
FREE_UNITS_PER_MONTH = 400
"""The Basic (free) plan on RapidAPI."""
LOOK_BACK_MIN = 60
MAX_WINDOW_MIN = 720
MAX_BYTES = 4_000_000
"""A busy hub over several hours, codeshares included, is a few hundred kB."""


def calls_per_day(refresh: timedelta) -> float:
    return 86400.0 / refresh.total_seconds()


def units_per_month(refresh: timedelta) -> int:
    return round(calls_per_day(refresh) * 30 * UNITS_PER_CALL)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class ScheduledFlight(_Frozen):
    number: str
    """Flight number without spaces (``BA117``)."""
    callsign: str | None = None
    airline: str | None = None
    status: str
    """AeroDataBox's status word, e.g. ``Boarding`` or ``Delayed``."""
    arriving: bool
    other_code: str | None = None
    """IATA (else ICAO) code of the origin (arrivals) or destination (departures)."""
    other_name: str | None = None
    scheduled: datetime
    """Airport-local time, with the airport's UTC offset."""
    revised: datetime | None = None
    """Estimated or actual time (gate, or runway when that is all there is)."""
    runway_time: datetime | None = None
    terminal: str | None = None
    gate: str | None = None
    runway: str | None = None
    codeshares: tuple[str, ...] = ()
    """Marketing flight numbers of the same flight."""


class Schedule(_Frozen):
    airport: str
    departures: tuple[ScheduledFlight, ...] = ()
    arrivals: tuple[ScheduledFlight, ...] = ()


# -- the wire format -----------------------------------------------------------------------


class _Wire(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _WireTime(_Wire):
    utc: str | None = None
    local: str | None = None

    def at(self) -> datetime | None:
        text = self.local or self.utc
        if not text:
            return None
        parsed = datetime.fromisoformat(text)  # "2026-11-29 14:35+00:00", "2026-11-29 14:35Z"
        return parsed if parsed.tzinfo is not None else None


class _WireAirport(_Wire):
    icao: str | None = None
    iata: str | None = None
    name: str | None = None
    shortName: str | None = None  # noqa: N815 - the wire name
    municipalityName: str | None = None  # noqa: N815


class _WireMovement(_Wire):
    airport: _WireAirport | None = None
    scheduledTime: _WireTime | None = None  # noqa: N815
    revisedTime: _WireTime | None = None  # noqa: N815
    runwayTime: _WireTime | None = None  # noqa: N815
    terminal: str | None = None
    gate: str | None = None
    runway: str | None = None


class _WireAirline(_Wire):
    name: str | None = None


class _WireFlight(_Wire):
    number: str
    callSign: str | None = None  # noqa: N815
    status: str = "Unknown"
    codeshareStatus: str = "Unknown"  # noqa: N815
    isCargo: bool = False  # noqa: N815
    airline: _WireAirline | None = None
    movement: _WireMovement | None = None


class _WireFids(_Wire):
    departures: list[_WireFlight] | None = None
    arrivals: list[_WireFlight] | None = None


def _clean(text: str | None) -> str | None:
    text = (text or "").strip()
    return text or None


def _flight(w: _WireFlight, *, arriving: bool) -> ScheduledFlight | None:
    m = w.movement
    scheduled = m.scheduledTime.at() if m and m.scheduledTime else None
    if m is None or scheduled is None:
        return None
    other = m.airport or _WireAirport()
    return ScheduledFlight(
        number="".join(w.number.upper().split()),
        callsign=_clean(w.callSign.upper() if w.callSign else None),
        airline=_clean(w.airline.name if w.airline else None),
        status=w.status,
        arriving=arriving,
        other_code=_clean(other.iata) or _clean(other.icao),
        other_name=_clean(other.municipalityName) or _clean(other.shortName) or _clean(other.name),
        scheduled=scheduled,
        revised=m.revisedTime.at() if m.revisedTime else None,
        runway_time=m.runwayTime.at() if m.runwayTime else None,
        terminal=_clean(m.terminal),
        gate=_clean(m.gate),
        runway=_clean(m.runway),
    )


def _fold_codeshares(flights: list[_WireFlight], *, arriving: bool) -> tuple[ScheduledFlight, ...]:
    """One row per operated flight; codeshare numbers attached to their operating flight."""
    operated: list[ScheduledFlight] = []
    marketing: list[ScheduledFlight] = []
    for w in flights:
        if w.isCargo:
            continue
        flight = _flight(w, arriving=arriving)
        if flight is None:
            continue
        (marketing if w.codeshareStatus == "IsCodeshared" else operated).append(flight)
    shares: dict[tuple[datetime, str | None], list[str]] = {}
    for f in marketing:
        shares.setdefault((f.scheduled, f.other_code), []).append(f.number)
    out = [
        f.model_copy(update={"codeshares": tuple(shares.get((f.scheduled, f.other_code), ()))})
        for f in operated
    ]
    out.sort(key=lambda f: (f.scheduled, f.number))
    return tuple(out)


def schedule_from_wire(icao: str, wire: _WireFids) -> Schedule:
    return Schedule(
        airport=icao,
        departures=_fold_codeshares(wire.departures or [], arriving=False),
        arrivals=_fold_codeshares(wire.arrivals or [], arriving=True),
    )


def parse_fids_json(icao: str, text: str | bytes) -> Schedule:
    return schedule_from_wire(icao, _WireFids.model_validate_json(text))


# -- simulated -----------------------------------------------------------------------------

_SIM_PLACES = (
    ("JFK", "New York JFK"),
    ("DXB", "Dubai"),
    ("CDG", "Paris"),
    ("AMS", "Amsterdam"),
    ("MAD", "Madrid"),
    ("EDI", "Edinburgh"),
    ("FRA", "Frankfurt"),
    ("SIN", "Singapore"),
    ("DUB", "Dublin"),
    ("ORD", "Chicago"),
    ("ZRH", "Zurich"),
    ("HKG", "Hong Kong"),
)
_SIM_SPACING_MIN = 7
_SIM_DEPARTURE_STEPS = ((0, "Departed"), (10, "GateClosed"), (30, "Boarding"))
"""Minutes before the (revised) time below which each status applies."""
_SIM_APPROACH_MIN = 12
_SIM_DELAYED_MIN = 15


def _sim_status(until_min: float, delay_min: int, *, arriving: bool) -> str:
    if arriving:
        if until_min < 0:
            return "Arrived"
        if until_min < _SIM_APPROACH_MIN:
            return "Approaching"
    else:
        for limit, status in _SIM_DEPARTURE_STEPS:
            if until_min < limit:
                return status
    return "Delayed" if delay_min >= _SIM_DELAYED_MIN else "Expected"


class SimulatedSchedule:
    """A deterministic board for any airport: a flight every 7 minutes each way.

    Flight numbers use the IATA test designator ``ZZ`` so they cannot be mistaken for
    real services; statuses follow the clock (boarding before departure, landed after
    arrival) and every status the board can show appears.
    """

    def __init__(self, airport: AirportInfo) -> None:
        self.airport = airport

    def _flight(self, slot: int, now: datetime, *, arriving: bool) -> ScheduledFlight:
        scheduled = datetime.fromtimestamp(slot * _SIM_SPACING_MIN * 60, now.tzinfo)
        seed = hashlib.sha256(f"{self.airport.icao}{slot}{arriving}".encode()).digest()
        code, name = _SIM_PLACES[seed[0] % len(_SIM_PLACES)]
        delay = (0, 0, 0, 0, 5, 25, 45)[seed[1] % 7]
        revised = scheduled + timedelta(minutes=delay)
        until = (revised - now).total_seconds() / 60
        cancelled = seed[2] % 23 == 0
        status = "Canceled" if cancelled else _sim_status(until, delay, arriving=arriving)
        return ScheduledFlight(
            number=f"ZZ{100 + slot % 900}",
            callsign=None,
            airline="Simulated Air",
            status=status,
            arriving=arriving,
            other_code=code,
            other_name=name,
            scheduled=scheduled,
            revised=None if cancelled else revised,
            terminal=f"{1 + seed[3] % 3}",
            gate=None if arriving else f"{chr(65 + seed[4] % 3)}{1 + seed[5] % 30}",
            codeshares=("ZY123",) if seed[6] % 5 == 0 else (),
        )

    def sample(self, now: datetime) -> Schedule:
        first = int(now.timestamp() // (_SIM_SPACING_MIN * 60)) - LOOK_BACK_MIN // _SIM_SPACING_MIN
        slots = range(first, first + 40)
        return Schedule(
            airport=self.airport.icao,
            departures=tuple(self._flight(s, now, arriving=False) for s in slots),
            arrivals=tuple(self._flight(s, now, arriving=True) for s in slots),
        )


# -- the provider --------------------------------------------------------------------------


class AeroDataBoxFids(Provider[Schedule]):
    """Departures and arrivals at one airport (paid/keyed; free plan 400 units a month)."""

    id = "aerodatabox"
    refresh_interval = timedelta(hours=4)
    stale_after = timedelta(hours=12)
    timeout = timedelta(seconds=20)
    backoff_base = timedelta(minutes=5)
    backoff_max = timedelta(hours=2)
    min_request_interval = timedelta(seconds=2)
    source = "aerodatabox.com"

    def __init__(
        self, airport: AirportInfo, *, api_key: str | None, gateway: Gateway, refresh: timedelta
    ) -> None:
        self.airport = airport
        self.gateway = gateway
        self._api_key = api_key
        self.refresh_interval = refresh
        self.stale_after = max(refresh * 3, timedelta(hours=1))
        self.window_min = min(
            MAX_WINDOW_MIN, LOOK_BACK_MIN + int(refresh.total_seconds()) // 60 + 180
        )

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.airport.icao, self.gateway, int(self.refresh_interval.total_seconds()))

    def headers(self) -> dict[str, str]:
        if not self._api_key:
            raise ValueError("A key is required for live AeroDataBox schedules")
        if self.gateway == "rapidapi":
            return {"X-RapidAPI-Key": self._api_key, "X-RapidAPI-Host": RAPIDAPI_HOST}
        if self.gateway == "apimarket":
            return {"x-api-market-key": self._api_key}
        return {"X-Api-Key": self._api_key}

    async def fetch(self, client: httpx.AsyncClient) -> Schedule:
        url = GATEWAYS[self.gateway] + FIDS_PATH.format(icao=self.airport.icao)
        params: dict[str, str | int | float] = {
            "offsetMinutes": -LOOK_BACK_MIN,
            "durationMinutes": self.window_min,
            "direction": "Both",
            "withLeg": "false",
            "withCancelled": "true",
            "withCodeshared": "true",
            "withCargo": "false",
            "withPrivate": "false",
            "withLocation": "false",
        }
        wire = await get_json(
            client,
            url,
            _WireFids,
            params=params,
            headers=self.headers(),
            max_bytes=MAX_BYTES,
            no_content=_WireFids(),
        )
        return schedule_from_wire(self.airport.icao, wire)

    def simulated(self) -> SimulatedSchedule:
        return SimulatedSchedule(self.airport)
