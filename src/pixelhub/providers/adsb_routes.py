"""Optional route lookup (departure and destination) by callsign, from adsbdb.com.

``GET https://api.adsbdb.com/v0/callsign/{CALLSIGN}`` (no key; the server rate-limits
at 512 requests a minute). The route data is David Taylor's and Jim Mason's and "may
not be copied, published, or incorporated into other databases without explicit
permission", so PixelHub only looks up the few aircraft it is about to show, keeps
the answers in memory for a few hours, and never stores or exports them. Callsign
routes are schedules, not flight plans: the app hides a route that does not fit the
aircraft's position. See docs/data-sources.md.
"""

from __future__ import annotations

import logging
import re
import time
from collections import OrderedDict
from collections.abc import Sequence
from typing import TYPE_CHECKING

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from pixelhub.providers.netguard import read_limited

if TYPE_CHECKING:
    from collections.abc import Callable

ADSBDB_URL = "https://api.adsbdb.com/v0/callsign/{callsign}"
ADSBDB_ATTRIBUTION = "Routes from adsbdb.com (route data by David Taylor and Jim Mason)"
AIRLINE_CALLSIGN = re.compile(r"^[A-Z]{3}[0-9][A-Z0-9]{0,4}$")
"""Scheduled flights (``BAW117``); registrations and military callsigns are skipped."""
FOUND_TTL_S = 6 * 3600.0
MISSING_TTL_S = 12 * 3600.0
FAILED_TTL_S = 10 * 60.0
LOOKUPS_PER_FETCH = 3
CONSIDERED = 6
"""Only the nearest few aircraft are looked up."""
MAX_ENTRIES = 256
MAX_BYTES = 16_000

log = logging.getLogger(__name__)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Airport(_Frozen):
    icao: str
    iata: str | None = None
    name: str
    city: str | None = None
    latitude: float
    longitude: float

    @property
    def code(self) -> str:
        """IATA when there is one (what passengers know), else ICAO."""
        return self.iata or self.icao


class Route(_Frozen):
    callsign: str
    origin: Airport
    destination: Airport
    airline: str | None = None


class _WireAirport(BaseModel):
    model_config = ConfigDict(extra="ignore")

    icao_code: str
    iata_code: str | None = None
    name: str
    municipality: str | None = None
    latitude: float
    longitude: float

    def airport(self) -> Airport:
        return Airport(
            icao=self.icao_code,
            iata=self.iata_code or None,
            name=self.name,
            city=self.municipality,
            latitude=self.latitude,
            longitude=self.longitude,
        )


class _WireAirline(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None


class _WireRoute(BaseModel):
    model_config = ConfigDict(extra="ignore")

    callsign: str
    airline: _WireAirline | None = None
    origin: _WireAirport
    destination: _WireAirport


class _WireBox(BaseModel):
    model_config = ConfigDict(extra="ignore")

    flightroute: _WireRoute


class _WireAnswer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    response: _WireBox | str


def parse_adsbdb_json(text: str | bytes) -> Route | None:
    """A callsign answer; ``None`` for adsbdb's ``{"response": "unknown callsign"}``."""
    answer = _WireAnswer.model_validate_json(text)
    if isinstance(answer.response, str):
        return None
    r = answer.response.flightroute
    return Route(
        callsign=r.callsign.upper(),
        origin=r.origin.airport(),
        destination=r.destination.airport(),
        airline=r.airline.name if r.airline else None,
    )


class RouteLookup:
    """A small in-memory cache of callsign -> route (or "none"), bounded in size and age."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._cache: OrderedDict[str, tuple[float, Route | None]] = OrderedDict()

    def _cached(self, callsign: str) -> tuple[bool, Route | None]:
        entry = self._cache.get(callsign)
        if entry is None or entry[0] < self._clock():
            return False, None
        return True, entry[1]

    def _store(self, callsign: str, route: Route | None, ttl: float) -> None:
        self._cache[callsign] = (self._clock() + ttl, route)
        self._cache.move_to_end(callsign)
        while len(self._cache) > MAX_ENTRIES:
            self._cache.popitem(last=False)

    async def _fetch(self, client: httpx.AsyncClient, callsign: str) -> None:
        url = ADSBDB_URL.format(callsign=callsign)
        try:
            async with client.stream("GET", url, headers={"Accept": "application/json"}) as resp:
                if resp.status_code == 404:  # noqa: PLR2004 - "unknown callsign"
                    self._store(callsign, None, MISSING_TTL_S)
                    return
                resp.raise_for_status()
                body = await read_limited(resp, MAX_BYTES)
            route = parse_adsbdb_json(body)
        except (httpx.HTTPError, ValidationError, ValueError) as exc:
            log.debug("route lookup for %s failed: %s", callsign, type(exc).__name__)
            self._store(callsign, None, FAILED_TTL_S)
            return
        found = route is not None and route.callsign == callsign
        self._store(callsign, route if found else None, FOUND_TTL_S if found else MISSING_TTL_S)

    async def lookup(
        self, client: httpx.AsyncClient, callsigns: Sequence[str]
    ) -> tuple[Route, ...]:
        """Routes for the first few airline callsigns (nearest first); never raises.

        At most ``LOOKUPS_PER_FETCH`` new requests per call; the rest wait for the
        next refresh. Failures are remembered briefly so nothing is hammered.
        """
        wanted = [c for c in dict.fromkeys(callsigns) if AIRLINE_CALLSIGN.fullmatch(c)]
        wanted = wanted[:CONSIDERED]
        budget = LOOKUPS_PER_FETCH
        routes: list[Route] = []
        for callsign in wanted:
            known, route = self._cached(callsign)
            if not known and budget > 0:
                budget -= 1
                await self._fetch(client, callsign)
                known, route = self._cached(callsign)
            if route is not None:
                routes.append(route)
        return tuple(routes)
