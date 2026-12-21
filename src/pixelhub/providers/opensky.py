"""OpenSky Network state vectors in a bounding box around the location.

``GET https://opensky-network.org/api/states/all?lamin=&lomin=&lamax=&lomax=&extended=1``.
Authentication is OAuth2 client credentials only (basic auth was retired): the owner
creates an API client on their OpenSky account page and stores ``opensky_client_id``
and ``opensky_client_secret`` under Settings -> API credentials. Tokens last 30
minutes. Without credentials the anonymous quota applies. Credits: a box up to 25
square degrees costs 1 credit; anonymous 400 a day, accounts 4 000 a day. OpenSky's
terms allow non-commercial use only. See docs/data-sources.md.

Implemented from the published REST documentation; the API host was not reachable
from the development environment, so this source is tested against documented
payloads only.
"""

from __future__ import annotations

import math
import time
from collections.abc import Hashable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict

from pixelhub.providers.adsb import Aircraft, Traffic, TrafficProvider
from pixelhub.providers.base import get_json
from pixelhub.providers.geo import KM_PER_NM

if TYPE_CHECKING:
    import httpx

STATES_URL = "https://opensky-network.org/api/states/all"
TOKEN_URL = (
    "https://auth.opensky-network.org/auth/realms/opensky-network/protocol/openid-connect/token"  # noqa: S105 - a URL
)
OPENSKY_ATTRIBUTION = "Aircraft data from The OpenSky Network (non-commercial use)"
FEET_PER_M = 3.28084
KT_PER_MS = 1.943844
FPM_PER_MS = 196.8504
TOKEN_MARGIN_S = 60.0
# Index -> field (OpenSky REST docs, "All State Vectors" response).
_ICAO24, _CALLSIGN, _LON, _LAT, _BARO, _GROUND, _VELOCITY, _TRACK, _VRATE = (
    0,
    1,
    5,
    6,
    7,
    8,
    9,
    10,
    11,
)
_GEO, _SQUAWK, _CATEGORY, _POSITION_TIME = 13, 14, 17, 3
_CATEGORIES = {2: "A1", 3: "A2", 4: "A3", 5: "A4", 6: "A5", 7: "A6", 8: "A7", 9: "B1", 10: "B2"}
_CATEGORIES |= {11: "B3", 12: "B4", 14: "B6", 15: "B7", 16: "C1", 17: "C2", 18: "C3"}
"""OpenSky's numeric category -> the ADS-B emitter category letters readsb uses."""


class _WireStates(BaseModel):
    model_config = ConfigDict(extra="ignore")

    time: int
    states: list[list[Any]] | None = None


class _WireToken(BaseModel):
    model_config = ConfigDict(extra="ignore")

    access_token: str
    expires_in: float = 1800.0


def _num(row: list[Any], index: int) -> float | None:
    value = row[index] if index < len(row) else None
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _text(row: list[Any], index: int) -> str | None:
    value = row[index] if index < len(row) else None
    return value.strip().upper() or None if isinstance(value, str) else None


def _aircraft(row: list[Any], now: int) -> Aircraft | None:
    lat, lon = _num(row, _LAT), _num(row, _LON)
    icao = _text(row, _ICAO24)
    if lat is None or lon is None or icao is None:
        return None
    baro = _num(row, _BARO)
    altitude_m = baro if baro is not None else _num(row, _GEO)
    on_ground = row[_GROUND] is True
    speed, vrate = _num(row, _VELOCITY), _num(row, _VRATE)
    category = _num(row, _CATEGORY)
    return Aircraft(
        hex=icao.lower(),
        callsign=_text(row, _CALLSIGN),
        category=_CATEGORIES.get(int(category)) if category is not None else None,
        latitude=lat,
        longitude=lon,
        altitude_ft=None if on_ground or altitude_m is None else round(altitude_m * FEET_PER_M),
        on_ground=on_ground,
        ground_speed_kt=None if speed is None else speed * KT_PER_MS,
        track_deg=_num(row, _TRACK),
        vertical_rate_fpm=None if vrate is None else round(vrate * FPM_PER_MS),
        squawk=_text(row, _SQUAWK),
        seen_s=None if (at := _num(row, _POSITION_TIME)) is None else max(0.0, now - at),
    )


def parse_opensky_json(text: str | bytes) -> Traffic:
    return _traffic(_WireStates.model_validate_json(text))


def _traffic(wire: _WireStates) -> Traffic:
    aircraft = [
        a for a in (_aircraft(row, wire.time) for row in wire.states or []) if a is not None
    ]
    return Traffic(aircraft=tuple(aircraft), observed_at=datetime.fromtimestamp(wire.time, UTC))


def bounding_box(lat: float, lon: float, radius_nm: float) -> dict[str, float]:
    km = radius_nm * KM_PER_NM
    dlat = km / 111.2
    dlon = km / (111.2 * max(0.05, math.cos(math.radians(lat))))
    return {
        "lamin": round(max(-90.0, lat - dlat), 4),
        "lamax": round(min(90.0, lat + dlat), 4),
        "lomin": round(max(-180.0, lon - dlon), 4),
        "lomax": round(min(180.0, lon + dlon), 4),
    }


class OpenSkyTraffic(TrafficProvider):
    """OpenSky state vectors; anonymous without credentials (every 5 minutes), else
    every minute (1 440 of an account's 4 000 daily credits)."""

    id = "opensky"
    refresh_interval = timedelta(minutes=5)
    stale_after = timedelta(minutes=15)
    timeout = timedelta(seconds=20)
    source = "opensky-network.org"

    def __init__(
        self,
        latitude: float,
        longitude: float,
        radius_nm: float,
        *,
        client_id: str | None = None,
        client_secret: str | None = None,
        routes: bool = False,
    ) -> None:
        super().__init__(latitude, longitude, radius_nm, routes=routes)
        self._credentials = (client_id, client_secret) if client_id and client_secret else None
        if self._credentials is not None:
            self.refresh_interval = timedelta(minutes=1)
            self.stale_after = timedelta(minutes=5)
        self._token: tuple[str, float] | None = None

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (*super().params, self._credentials is not None)

    async def _bearer(self, client: httpx.AsyncClient) -> dict[str, str] | None:
        if self._credentials is None:
            return None
        if self._token is None or self._token[1] < time.monotonic():
            client_id, secret = self._credentials
            response = await client.post(
                TOKEN_URL,
                data={
                    "grant_type": "client_credentials",
                    "client_id": client_id,
                    "client_secret": secret,
                },
            )
            response.raise_for_status()
            token = _WireToken.model_validate_json(response.content)
            expires = time.monotonic() + max(0.0, token.expires_in - TOKEN_MARGIN_S)
            self._token = (token.access_token, expires)
        return {"Authorization": f"Bearer {self._token[0]}"}

    async def fetch(self, client: httpx.AsyncClient) -> Traffic:
        query: dict[str, str | int | float] = {
            **bounding_box(self.latitude, self.longitude, self.radius_nm),
            "extended": 1,
        }
        try:
            wire = await get_json(
                client, STATES_URL, _WireStates, params=query, headers=await self._bearer(client)
            )
        except Exception:
            self._token = None  # an expired or revoked token: get a new one next time
            raise
        return await self._with_routes(client, _traffic(wire))
