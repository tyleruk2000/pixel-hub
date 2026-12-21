"""Import the latest SimBrief OFP on demand. SimBrief forbids polling this endpoint."""

from __future__ import annotations

import asyncio
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import RootModel, ValidationError

from pixelhub.providers import USER_AGENT
from pixelhub.providers.base import get_json
from pixelhub.providers.netguard import ResponseTooLargeError

URL = "https://www.simbrief.com/api/xml.fetcher.php"
MAX_BYTES = 4 * 1024 * 1024
TIMEOUT_S = 10
MAX_FIXES = 256
MAX_LATITUDE = 90
MAX_LONGITUDE = 180

LatLon = tuple[float, float]


@dataclass(frozen=True, slots=True)
class Fix:
    ident: str
    coordinates: LatLon


@dataclass(frozen=True, slots=True)
class SimBriefPlan:
    origin: str
    destination: str
    route: str
    origin_position: LatLon | None = None
    destination_position: LatLon | None = None
    fixes: tuple[Fix, ...] = ()
    route_nm: float | None = None
    departure_at: datetime | None = None
    arrival_at: datetime | None = None
    block_fuel: float | None = None
    fuel_units: str | None = None


class SimBriefImportError(ValueError):
    """A concise action error that does not expose the pilot's alias or URL."""


def _object(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: object, length: int) -> str:
    return " ".join(value.split())[:length] if isinstance(value, str) else ""


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        parsed = float(value)
    except (ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) else None


def _time(value: object) -> datetime | None:
    try:
        if (seconds := _number(value)) is not None:
            return datetime.fromtimestamp(seconds, UTC) if seconds > 0 else None
        if isinstance(value, str):
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.astimezone(UTC) if parsed.tzinfo else None
    except (ValueError, OSError, OverflowError):
        return None
    return None


def _position(data: dict[str, Any]) -> LatLon | None:
    lat, lon = _number(data.get("pos_lat")), _number(data.get("pos_long"))
    if (
        lat is not None
        and lon is not None
        and abs(lat) <= MAX_LATITUDE
        and abs(lon) <= MAX_LONGITUDE
    ):
        return lat, lon
    return None


def _fixes(value: object) -> tuple[Fix, ...]:
    rows = value if isinstance(value, list) else [value]
    fixes = []
    for raw in rows[:MAX_FIXES]:
        row = _object(raw)
        ident = _text(row.get("ident"), 16)
        point = _position(row)
        if ident and point is not None:
            fixes.append(Fix(ident, point))
    return tuple(fixes)


def _positive(value: object) -> float | None:
    result = _number(value)
    return result if result is not None and result > 0 else None


def parse_ofp(data: dict[str, Any]) -> SimBriefPlan:
    origin, dest = _object(data.get("origin")), _object(data.get("destination"))
    dep = _text(origin.get("icao_code"), 12).upper()
    arr = _text(dest.get("icao_code"), 12).upper()
    if not all(re.fullmatch(r"[A-Z0-9]{3,5}", code) for code in (dep, arr)):
        raise SimBriefImportError("SimBrief did not return a usable flight plan")
    general, times = _object(data.get("general")), _object(data.get("times"))
    unit = _text(_object(data.get("params")).get("units"), 8).lower()
    return SimBriefPlan(
        dep,
        arr,
        _text(general.get("route"), 1000),
        origin_position=_position(origin),
        destination_position=_position(dest),
        fixes=_fixes(_object(data.get("navlog")).get("fix")),
        route_nm=_positive(general.get("route_distance")),
        departure_at=_time(times.get("est_out")),
        arrival_at=_time(times.get("est_in")),
        block_fuel=_positive(_object(data.get("fuel")).get("plan_ramp")),
        fuel_units=unit if unit in {"kgs", "lbs"} else None,
    )


async def fetch_latest(client: httpx.AsyncClient, alias: str) -> SimBriefPlan:
    """Fetch one OFP by configured Navigraph alias, without login or API key."""
    try:
        response = await get_json(
            client,
            URL,
            RootModel[dict[str, Any]],
            max_bytes=MAX_BYTES,
            params={"username": alias, "client": "PixelHub", "json": "v2"},
        )
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == httpx.codes.BAD_REQUEST:
            raise SimBriefImportError("SimBrief found no flight plan for that alias") from None
        raise SimBriefImportError("SimBrief is temporarily unavailable") from None
    except (httpx.HTTPError, ResponseTooLargeError, ValidationError):
        raise SimBriefImportError("Could not read the SimBrief flight plan") from None
    return parse_ofp(response.root)


async def import_latest(alias: str) -> SimBriefPlan:
    """One bounded HTTP request. There is no schedule, automatic retry or cache."""
    try:
        async with (
            asyncio.timeout(TIMEOUT_S),
            httpx.AsyncClient(
                headers={"User-Agent": USER_AGENT},
                follow_redirects=False,
                trust_env=False,
            ) as client,
        ):
            return await fetch_latest(client, alias)
    except TimeoutError:
        raise SimBriefImportError("SimBrief did not respond in time") from None
