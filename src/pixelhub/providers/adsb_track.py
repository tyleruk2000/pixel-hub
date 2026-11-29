"""Following one named flight anywhere: adsb.lol's lookup by callsign, registration or
ICAO address.

Verified against the live API on 2026-11-29 (``https://api.adsb.lol/api/openapi.json``
and real answers, recorded in ``tests/fixtures/adsblol_*``):

* ``GET /v2/callsign/{callsign}``, ``/v2/reg/{registration}`` (alias
  ``/v2/registration/``) and ``/v2/hex/{icao_hex}`` (alias ``/v2/icao/``) answer
  the same envelope as the point query: ``{"ac": [...], "now": ms, "total": n}``;
  an aircraft that is not being received gives ``"ac": []`` and ``"total": 0``.
* All are metered like the point query and share one quota per IP address:
  the response headers read ``x-ratelimit-limit: 500, 500;w=86400``. A tracked
  flight is therefore polled every few minutes at most (``LOOKUP_UNKEYED_MIN``),
  under the same provider id as the area query so requests are spaced together.

Positions older than five minutes are dropped by the parser, as for the area
query: the app keeps the last sighting and says how old it is.
"""

from __future__ import annotations

import math
import re
from collections.abc import Hashable
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Literal
from urllib.parse import quote

from pixelhub.providers.adsb import (
    ADSB_LOL_KEYED_MIN,
    Aircraft,
    Traffic,
    _WireFeed,
    traffic_from_wire,
)
from pixelhub.providers.adsb_routes import Airport, Route, RouteLookup
from pixelhub.providers.airline_codes import IATA_TO_ICAO
from pixelhub.providers.airports import find_airport
from pixelhub.providers.base import Provider, get_json
from pixelhub.providers.geo import bearing_deg, destination, distance_km

if TYPE_CHECKING:
    from datetime import datetime

    import httpx

LOOKUP_URL = "https://api.adsb.lol/v2/{kind}/{value}"
LOOKUP_UNKEYED_MIN = timedelta(minutes=5)
"""Without a key: at most one request per tracked flight every five minutes (288 a day)."""
DAILY_QUOTA = 500
Kind = Literal["callsign", "reg", "hex"]
_HEX = re.compile(r"^~?[0-9A-F]{6}$")
_REG = re.compile(r"^([A-Z0-9]{1,2}-[A-Z0-9]{2,5}|N[0-9][0-9A-Z]{1,4})$")
_FLIGHT = re.compile(r"^([A-Z0-9]{2})0*([0-9]{1,4}[A-Z]?)$")
_CALLSIGN = re.compile(r"^[A-Z0-9]{2,8}$")


@dataclass(frozen=True, slots=True)
class Ident:
    """What to look up: ``callsign`` (``BAW118``), ``reg`` (``G-YMMH``) or ``hex``."""

    kind: Kind
    value: str


def parse_ident(text: str) -> Ident:  # noqa: PLR0911
    """A flight number, callsign, registration or ICAO address, as the owner typed it.

    ``BA118`` and ``BA 0118`` become the ICAO callsign ``BAW118`` (the first ICAO
    designator in PixelHub's airline table); ``BAW118`` stays as it is. Prefix
    ``reg:`` or ``hex:`` to be explicit. Some airlines fly under callsigns that do not
    match their flight numbers: then give the callsign itself.
    """
    raw = "".join(text.upper().split())
    if raw.startswith(("HEX:", "ICAO:")):
        return Ident("hex", raw.split(":", 1)[1].lstrip("~").lower())
    if raw.startswith(("REG:", "REGISTRATION:")):
        return Ident("reg", raw.split(":", 1)[1])
    if _REG.fullmatch(raw) and "-" in raw:
        return Ident("reg", raw)
    flight = _FLIGHT.fullmatch(raw)
    if flight and flight.group(1) in IATA_TO_ICAO:
        return Ident("callsign", IATA_TO_ICAO[flight.group(1)][0] + flight.group(2))
    if _HEX.fullmatch(raw) and any(ch.isdigit() for ch in raw):
        return Ident("hex", raw.lstrip("~").lower())
    if _REG.fullmatch(raw):
        return Ident("reg", raw)
    if not _CALLSIGN.fullmatch(raw):
        raise ValueError(f"not a flight number, callsign, registration or ICAO address: {text!r}")
    return Ident("callsign", raw)


def daily_requests(tracked: int, poll: timedelta, area_poll: timedelta | None) -> int:
    """Requests a day for ``tracked`` flights polled every ``poll`` plus the area query."""
    day = timedelta(days=1)
    total = tracked * math.ceil(day / poll)
    if area_poll is not None:
        total += math.ceil(day / area_poll)
    return total


def pick(traffic: Traffic) -> Aircraft | None:
    """The aircraft the answer is about (a callsign can be on several: the freshest)."""
    if not traffic.aircraft:
        return None
    return min(traffic.aircraft, key=lambda a: (a.seen_s if a.seen_s is not None else 1e9, a.hex))


class TrackedFlightProvider(Provider[Traffic]):
    """One tracked flight from adsb.lol (shares the ``adsb-lol`` id, quota and spacing)."""

    id = "adsb-lol"
    refresh_interval = LOOKUP_UNKEYED_MIN
    stale_after = timedelta(minutes=30)
    timeout = timedelta(seconds=15)
    min_request_interval = timedelta(seconds=2)
    backoff_base = timedelta(seconds=60)
    source = "adsb.lol"

    def __init__(
        self,
        ident: Ident,
        *,
        api_key: str | None = None,
        poll: timedelta | None = None,
        routes: bool = False,
        simulated_route: tuple[str, str] | None = None,
    ) -> None:
        self.ident = ident
        self._api_key = api_key
        floor = ADSB_LOL_KEYED_MIN if api_key else LOOKUP_UNKEYED_MIN
        self.refresh_interval = max(floor, poll or LOOKUP_UNKEYED_MIN)
        self.stale_after = max(self.refresh_interval * 3, timedelta(minutes=15))
        self.with_routes = routes
        self._routes = RouteLookup()
        self._sim_route = simulated_route

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (
            "track",
            self.ident.kind,
            self.ident.value,
            self.with_routes,
            int(self.refresh_interval.total_seconds()),
        )

    async def fetch(self, client: httpx.AsyncClient) -> Traffic:
        url = LOOKUP_URL.format(kind=self.ident.kind, value=quote(self.ident.value, safe=""))
        headers = {"x-api-key": self._api_key} if self._api_key else None
        traffic = traffic_from_wire(await get_json(client, url, _WireFeed, headers=headers))
        found = pick(traffic)
        traffic = traffic.model_copy(update={"aircraft": (found,) if found else ()})
        if self.with_routes and found is not None and found.callsign:
            traffic = traffic.model_copy(
                update={"routes": await self._routes.lookup(client, [found.callsign])}
            )
        return traffic

    def simulated(self) -> SimulatedTrackedFlight:
        return SimulatedTrackedFlight(self.ident, self._sim_route or ("BLR", "LHR"))


@dataclass(frozen=True, slots=True)
class _Leg:
    origin: Airport
    destination: Airport


class SimulatedTrackedFlight:
    """A made-up flight between two real airports, repeating: on the ground at the
    origin, then flying the great circle (480 kt in the cruise), then landed."""

    BEFORE, AFTER = 0.06, 0.1
    """Shares of the period on the ground before departure and after landing."""

    def __init__(self, ident: Ident, codes: tuple[str, str]) -> None:
        self.ident = ident
        ends = [find_airport(c) for c in codes]
        if ends[0] is None or ends[1] is None:
            ends = [find_airport("BLR"), find_airport("LHR")]
        a, b = ends
        assert a is not None  # noqa: S101 - bundled airports
        assert b is not None  # noqa: S101
        self.leg = _Leg(
            Airport(
                icao=a.icao,
                iata=a.iata,
                name=a.name,
                city=a.city,
                latitude=a.latitude,
                longitude=a.longitude,
            ),
            Airport(
                icao=b.icao,
                iata=b.iata,
                name=b.name,
                city=b.city,
                latitude=b.latitude,
                longitude=b.longitude,
            ),
        )
        hours = distance_km(a.latitude, a.longitude, b.latitude, b.longitude) / (480 * 1.852) + 0.4
        self.period_s = hours * 3600 / (1 - self.BEFORE - self.AFTER)

    def sample(self, now: datetime) -> Traffic:
        o, d = self.leg.origin, self.leg.destination
        total = distance_km(o.latitude, o.longitude, d.latitude, d.longitude)
        cycle = (now.timestamp() % self.period_s) / self.period_s
        flying = (cycle - self.BEFORE) / (1 - self.BEFORE - self.AFTER)
        callsign = self.ident.value.upper() if self.ident.kind == "callsign" else "SIM118"
        registration = self.ident.value.upper() if self.ident.kind == "reg" else "G-SIMA"
        hexid = self.ident.value if self.ident.kind == "hex" else "5abcde"
        route = Route(callsign=callsign, origin=o, destination=d)
        if flying <= 0 or flying >= 1:
            at = o if flying <= 0 else d
            plane = Aircraft(
                hex=hexid,
                callsign=callsign,
                registration=registration,
                type_code="B789",
                category="A5",
                latitude=at.latitude,
                longitude=at.longitude,
                on_ground=True,
                ground_speed_kt=0.0,
                seen_s=1.0,
            )
            return Traffic(aircraft=(plane,), observed_at=now, routes=(route,))
        km = total * flying
        lat, lon = destination(
            o.latitude,
            o.longitude,
            bearing_deg(o.latitude, o.longitude, d.latitude, d.longitude),
            km,
        )
        to_go = total - km
        climb = min(1.0, km / 250.0)
        descent = min(1.0, to_go / 220.0)
        altitude = round(38000 * min(climb, descent), -2)
        rate = 2200 if climb < 1 else (-1800 if descent < 1 else 0)
        speed = 480.0 if min(climb, descent) >= 1 else 300.0 + 180.0 * min(climb, descent)
        plane = Aircraft(
            hex=hexid,
            callsign=callsign,
            registration=registration,
            type_code="B789",
            category="A5",
            latitude=lat,
            longitude=lon,
            altitude_ft=int(altitude),
            ground_speed_kt=speed,
            track_deg=bearing_deg(lat, lon, d.latitude, d.longitude),
            vertical_rate_fpm=rate,
            seen_s=1.0,
        )
        return Traffic(aircraft=(plane,), observed_at=now, routes=(route,))
