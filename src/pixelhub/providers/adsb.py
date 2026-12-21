"""ADS-B traffic near a point: one model for every source, the readsb JSON parser,
simulated traffic and the readsb-format sources (adsb.lol, a local receiver, and the
paid ADS-B Exchange API).

adsb.lol (``api.adsb.lol/v2/point/{lat}/{lon}/{radius_nm}``) and ADS-B Exchange
answer in the readsb "v2" format (``{"ac": [...], "now": <ms>}``); a local readsb,
dump1090-fa or tar1090 serves ``aircraft.json`` (``{"aircraft": [...], "now": <s>}``)
with the same per-aircraft keys. Keys are omitted when unknown, so every field here
is optional except the ICAO address and the position. See docs/data-sources.md.
"""

from __future__ import annotations

import math
from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from pixelhub.providers.adsb_routes import Airport, Route, RouteLookup
from pixelhub.providers.base import Provider, get_json
from pixelhub.providers.geo import KM_PER_NM, bearing_deg, destination, distance_km
from pixelhub.providers.netguard import fetch_json, guarded_client

if TYPE_CHECKING:
    import httpx

ADSB_LOL_URL = "https://api.adsb.lol/v2/point/{lat:.4f}/{lon:.4f}/{radius}"
ADSB_EXCHANGE_URL = (
    "https://gateway.adsbexchange.com/api/aircraft/v2/lat/{lat:.4f}/lon/{lon:.4f}/dist/{radius}"
)
ADSB_LOL_ATTRIBUTION = "Aircraft data from adsb.lol (ODbL 1.0)"
ADSB_LOL_ATTRIBUTION_URL = "https://www.adsb.lol/docs/open-data/api/"
MAX_RADIUS_NM = 250
"""adsb.lol and ADS-B Exchange answer radius queries up to 250 nm."""
MAX_AIRCRAFT = 400
"""Entries kept from one answer (a busy receiver tracks a few hundred)."""
MAX_POSITION_AGE_S = 300.0
"""Positions older than this are dropped here (readsb keeps aircraft for a while after
losing them); the app applies its own, stricter, configurable limit."""
ADSB_LOL_UNKEYED_MIN = timedelta(seconds=180)
"""500 requests a day per IP without a key: never poll faster than every 3 minutes."""
ADSB_LOL_KEYED_MIN = timedelta(seconds=15)
EMERGENCY_SQUAWKS = {"7500": "hijack", "7600": "radio", "7700": "emergency"}
RECEIVER_CONTENT_TYPES = ("application/json", "text/json", "text/plain")
"""Some receiver web servers serve aircraft.json as text."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Aircraft(_Frozen):
    hex: str
    """24-bit ICAO address, lower-case hex (``~`` prefix: a non-ICAO address)."""
    callsign: str | None = None
    registration: str | None = None
    type_code: str | None = None
    """ICAO type designator (``A320``), from the source's aircraft database."""
    category: str | None = None
    """ADS-B emitter category: ``A1`` light ... ``A5`` heavy, ``A7`` rotorcraft, ``B*``, ``C*``."""
    latitude: float
    longitude: float
    altitude_ft: int | None = None
    """Barometric altitude (geometric when only that is known)."""
    on_ground: bool = False
    ground_speed_kt: float | None = None
    track_deg: float | None = None
    vertical_rate_fpm: int | None = None
    squawk: str | None = None
    emergency: str | None = None
    """``emergency``/``radio``/``hijack`` (from the squawk) or the ADS-B emergency status."""
    military: bool = False
    seen_s: float | None = None
    """How old the position was when the source answered (readsb ``seen_pos``)."""


class Traffic(_Frozen):
    aircraft: tuple[Aircraft, ...] = ()
    observed_at: datetime | None = None
    """When the source generated the data (None if it did not say)."""
    routes: tuple[Route, ...] = ()
    """Looked-up routes, by callsign (only when route lookup is on)."""

    def route(self, callsign: str | None) -> Route | None:
        return next((r for r in self.routes if callsign and r.callsign == callsign), None)

    def advanced(self, seconds: float) -> Traffic:
        """Every airborne aircraft moved ``seconds`` along its track (dead reckoning).

        Used for simulated traffic only, whose aircraft fly straight lines, so the
        screen animates between samples. Live positions are never extrapolated.
        """
        moved = []
        for a in self.aircraft:
            if a.on_ground or a.ground_speed_kt is None or a.track_deg is None:
                moved.append(a)
                continue
            km = a.ground_speed_kt * KM_PER_NM * seconds / 3600.0
            lat, lon = destination(a.latitude, a.longitude, a.track_deg, km)
            alt = a.altitude_ft
            if alt is not None and a.vertical_rate_fpm:
                alt = max(0, round(alt + a.vertical_rate_fpm * seconds / 60.0))
            update = {"latitude": lat, "longitude": lon, "altitude_ft": alt}
            moved.append(a.model_copy(update=update))
        observed = self.observed_at + timedelta(seconds=seconds) if self.observed_at else None
        return self.model_copy(update={"aircraft": tuple(moved), "observed_at": observed})


# -- the readsb format ---------------------------------------------------------------------


class _WireAircraft(BaseModel):
    model_config = ConfigDict(extra="ignore")

    hex: str
    flight: str | None = None
    r: str | None = None
    t: str | None = None
    category: str | None = None
    lat: float | None = None
    lon: float | None = None
    alt_baro: float | str | None = None
    alt_geom: float | None = None
    gs: float | None = None
    track: float | None = None
    baro_rate: float | None = None
    geom_rate: float | None = None
    squawk: str | None = None
    emergency: str | None = None
    dbFlags: int | None = None  # noqa: N815 - the wire name
    seen_pos: float | None = None
    # Older dump1090 builds:
    altitude: float | str | None = None
    speed: float | None = None
    vert_rate: float | None = None


class _WireFeed(BaseModel):
    model_config = ConfigDict(extra="ignore")

    now: float | None = None
    ac: list[_WireAircraft] | None = None
    aircraft: list[_WireAircraft] | None = None


def _clean(text: str | None) -> str | None:
    text = (text or "").strip().upper()
    return text or None


def _aircraft(w: _WireAircraft) -> Aircraft | None:
    if w.lat is None or w.lon is None:
        return None
    if w.seen_pos is not None and w.seen_pos > MAX_POSITION_AGE_S:
        return None
    baro = w.alt_baro if w.alt_baro is not None else w.altitude
    on_ground = baro == "ground"
    altitude = baro if isinstance(baro, (int, float)) else w.alt_geom
    rate = w.baro_rate if w.baro_rate is not None else w.geom_rate
    rate = rate if rate is not None else w.vert_rate
    squawk = _clean(w.squawk)
    emergency = EMERGENCY_SQUAWKS.get(squawk or "")
    if emergency is None and w.emergency not in (None, "none"):
        emergency = w.emergency
    return Aircraft(
        hex=w.hex.strip().lower(),
        callsign=_clean(w.flight),
        registration=_clean(w.r),
        type_code=_clean(w.t),
        category=_clean(w.category),
        latitude=w.lat,
        longitude=w.lon,
        altitude_ft=None if on_ground or altitude is None else round(altitude),
        on_ground=on_ground,
        ground_speed_kt=w.gs if w.gs is not None else w.speed,
        track_deg=w.track,
        vertical_rate_fpm=None if rate is None else round(rate),
        squawk=squawk,
        emergency=emergency,
        military=bool((w.dbFlags or 0) & 1),
        seen_s=w.seen_pos,
    )


def traffic_from_wire(feed: _WireFeed) -> Traffic:
    entries = feed.ac if feed.ac is not None else (feed.aircraft or [])
    aircraft = [a for a in (_aircraft(w) for w in entries) if a is not None]
    observed = None
    if feed.now is not None:
        seconds = feed.now / 1000.0 if feed.now > 1e11 else feed.now  # noqa: PLR2004 - ms vs s
        observed = datetime.fromtimestamp(seconds, UTC)
    return Traffic(aircraft=tuple(aircraft[:MAX_AIRCRAFT]), observed_at=observed)


def parse_readsb_json(text: str | bytes) -> Traffic:
    """An adsb.lol/ADS-B Exchange v2 answer or a receiver's ``aircraft.json``."""
    return traffic_from_wire(_WireFeed.model_validate_json(text))


# -- simulated traffic ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _SimFlight:
    callsign: str
    registration: str
    type_code: str
    category: str
    track: float
    offset_km: float
    """Closest approach to the centre (signed: right of track positive)."""
    ground_speed_kt: float
    altitude_ft: int
    vertical_rate_fpm: int
    period_s: int
    phase: float
    route: tuple[str, str] | None = None
    military: bool = False


_SIM_FLIGHTS = (
    _SimFlight(
        "BAW117", "G-STBA", "B77W", "A5", 282, 2.5, 470, 36000, 0, 900, 0.48, ("LHR", "JFK")
    ),
    _SimFlight(
        "EZY48KT", "G-UZHA", "A20N", "A3", 52, -6, 290, 9000, 1800, 1200, 0.15, ("LGW", "EDI")
    ),
    _SimFlight("GBXYZ", "G-BXYZ", "C172", "A1", 168, 1.2, 98, 2300, 0, 2400, 0.62),
    _SimFlight("HLE71", "G-NHEM", "EC35", "A7", 115, -3.5, 125, 1400, -300, 1800, 0.33),
    _SimFlight(
        "RRR4421", "ZZ336", "A332", "A5", 10, 14, 410, 24000, -900, 1500, 0.8, military=True
    ),
)


class SimulatedTraffic:
    """A few aircraft on straight lines through the area, positions a function of ``now``.

    Each repeats every ``period_s`` with its own phase, so the area is sometimes busy
    and sometimes empty; the routes are clearly made up (``state()`` marks the data
    simulated and the matrix shows ``SIM``).
    """

    def __init__(self, latitude: float, longitude: float) -> None:
        self.latitude, self.longitude = latitude, longitude

    def sample(self, now: datetime) -> Traffic:
        aircraft = []
        routes = []
        t = now.timestamp()
        for i, f in enumerate(_SIM_FLIGHTS):
            span_km = f.ground_speed_kt * KM_PER_NM * f.period_s / 3600.0
            fraction = (t / f.period_s + f.phase) % 1.0
            along = (fraction - 0.5) * span_km
            elapsed_s = fraction * f.period_s
            base = destination(self.latitude, self.longitude, f.track + 90.0, f.offset_km)
            lat, lon = destination(*base, f.track, along)
            track = bearing_deg(lat, lon, *destination(*base, f.track, along + 1.0))
            altitude = max(500, round(f.altitude_ft + f.vertical_rate_fpm * (elapsed_s / 60 - 2)))
            aircraft.append(
                Aircraft(
                    hex=f"5{i:05x}",
                    callsign=f.callsign,
                    registration=f.registration,
                    type_code=f.type_code,
                    category=f.category,
                    latitude=lat,
                    longitude=lon,
                    altitude_ft=altitude,
                    ground_speed_kt=f.ground_speed_kt,
                    track_deg=track,
                    vertical_rate_fpm=f.vertical_rate_fpm,
                    squawk=f"{4000 + i * 111:04d}",
                    military=f.military,
                )
            )
            if f.route is not None:
                routes.append(_sim_route(f.callsign, f.route, f.track, lat, lon))
        return Traffic(aircraft=tuple(aircraft), observed_at=now, routes=tuple(routes))


def _sim_route(
    callsign: str, codes: tuple[str, str], track: float, lat: float, lon: float
) -> Route:
    """Made-up endpoints on the flight's own line, so the progress bar has meaning."""
    ends = (destination(lat, lon, track + 180.0, 420.0), destination(lat, lon, track, 1150.0))
    origin, dest = (
        Airport(icao=f"S{code}", iata=code, name=f"{code} (simulated)", latitude=la, longitude=lo)
        for code, (la, lo) in zip(codes, ends, strict=True)
    )
    return Route(callsign=callsign, origin=origin, destination=dest)


# -- readsb-format sources -----------------------------------------------------------------


def query_radius_nm(radius_nm: float) -> int:
    """How far to ask: three times the display radius (for the "beyond" count), capped."""
    return max(1, min(MAX_RADIUS_NM, math.ceil(max(radius_nm * 3, radius_nm + 10))))


class TrafficProvider(Provider[Traffic]):
    """Shared parts: a centre and radius, optional route lookups, simulated traffic."""

    backoff_base = timedelta(seconds=30)

    def __init__(
        self, latitude: float, longitude: float, radius_nm: float, *, routes: bool = False
    ) -> None:
        self.latitude, self.longitude = latitude, longitude
        self.radius_nm = query_radius_nm(radius_nm)
        self.with_routes = routes
        self._routes = RouteLookup()

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (round(self.latitude, 2), round(self.longitude, 2), self.radius_nm, self.with_routes)

    async def _with_routes(self, client: httpx.AsyncClient, traffic: Traffic) -> Traffic:
        if not self.with_routes:
            return traffic
        nearest = sorted(
            (a for a in traffic.aircraft if a.callsign and not a.on_ground),
            key=lambda a: distance_km(self.latitude, self.longitude, a.latitude, a.longitude),
        )
        callsigns: Sequence[str] = [a.callsign for a in nearest if a.callsign]
        return traffic.model_copy(update={"routes": await self._routes.lookup(client, callsigns)})

    def simulated(self) -> SimulatedTraffic:
        return SimulatedTraffic(self.latitude, self.longitude)


class AdsbLolTraffic(TrafficProvider):
    """adsb.lol's free v2 point query. No key: 500 requests a day per IP (so at most one
    every 3 minutes); a free key from adsb.lol raises the quota."""

    id = "adsb-lol"
    refresh_interval = timedelta(minutes=4)
    stale_after = timedelta(minutes=12)
    timeout = timedelta(seconds=15)
    min_request_interval = timedelta(seconds=2)
    source = "adsb.lol"

    def __init__(
        self,
        latitude: float,
        longitude: float,
        radius_nm: float,
        *,
        api_key: str | None = None,
        poll: timedelta | None = None,
        routes: bool = False,
    ) -> None:
        super().__init__(latitude, longitude, radius_nm, routes=routes)
        self._api_key = api_key
        floor = ADSB_LOL_KEYED_MIN if api_key else ADSB_LOL_UNKEYED_MIN
        self.refresh_interval = max(floor, poll or type(self).refresh_interval)
        self.stale_after = max(self.refresh_interval * 3, timedelta(minutes=5))

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (*super().params, int(self.refresh_interval.total_seconds()))

    async def fetch(self, client: httpx.AsyncClient) -> Traffic:
        url = ADSB_LOL_URL.format(lat=self.latitude, lon=self.longitude, radius=self.radius_nm)
        headers = {"x-api-key": self._api_key} if self._api_key else None
        feed = await get_json(client, url, _WireFeed, headers=headers)
        return await self._with_routes(client, traffic_from_wire(feed))


class AdsbExchangeTraffic(TrafficProvider):
    """ADS-B Exchange's enterprise API (requires a paid subscription and its key).

    Implemented from the published OpenAPI document; not verified against the paid
    service (see docs/data-sources.md)."""

    id = "adsbexchange"
    refresh_interval = timedelta(seconds=30)
    stale_after = timedelta(minutes=3)
    timeout = timedelta(seconds=15)
    source = "adsbexchange.com"

    def __init__(
        self,
        latitude: float,
        longitude: float,
        radius_nm: float,
        *,
        api_key: str | None,
        routes: bool = False,
    ) -> None:
        super().__init__(latitude, longitude, radius_nm, routes=routes)
        self._api_key = api_key

    async def fetch(self, client: httpx.AsyncClient) -> Traffic:
        if not self._api_key:
            raise ValueError("A key is required for live ADS-B Exchange data")
        url = ADSB_EXCHANGE_URL.format(lat=self.latitude, lon=self.longitude, radius=self.radius_nm)
        headers = {"x-api-key": self._api_key, "Accept-Encoding": "gzip"}
        feed = await get_json(client, url, _WireFeed, headers=headers)
        return await self._with_routes(client, traffic_from_wire(feed))


class ReceiverTraffic(TrafficProvider):
    """A readsb / dump1090-fa / tar1090 ``aircraft.json`` on the owner's network.

    The URL is user-supplied, so it is fetched through the SSRF guard with the
    explicit LAN opt-in (``allow_private``), never with the shared client. Works with
    no internet connection (route lookups, if on, then simply find nothing).
    """

    id = "adsb-receiver"
    refresh_interval = timedelta(seconds=5)
    stale_after = timedelta(seconds=60)
    timeout = timedelta(seconds=8)
    backoff_base = timedelta(seconds=10)
    backoff_max = timedelta(minutes=5)
    source = "receiver"

    def __init__(
        self, url: str, latitude: float, longitude: float, radius_nm: float, *, routes: bool = False
    ) -> None:
        super().__init__(latitude, longitude, radius_nm, routes=routes)
        self.url = url

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.url, *super().params)

    async def fetch(self, client: httpx.AsyncClient) -> Traffic:
        async with guarded_client(allow_private=True, timeout=6.0) as lan:
            body = await fetch_json(lan, self.url, content_types=RECEIVER_CONTENT_TYPES)
        return await self._with_routes(client, traffic_from_wire(_WireFeed.model_validate(body)))
