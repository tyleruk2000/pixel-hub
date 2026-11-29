"""VATSIM's public data feed, shared across all pilot lookups on the hub."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from pixelhub.providers.base import Provider, get_json

if TYPE_CHECKING:
    from datetime import datetime

    import httpx

VATSIM = "vatsim"
URL = "https://data.vatsim.net/v3/vatsim-data.json"
# The feed was 1.13 MB with 1,165 connections during verification.
MAX_BYTES = 8 * 1024 * 1024


class FiledPlan(BaseModel):
    model_config = ConfigDict(frozen=True)
    departure: str = Field(default="", max_length=8)
    arrival: str = Field(default="", max_length=8)
    route: str = Field(default="", max_length=10000)


class VatsimPilot(BaseModel):
    """Network-reported telemetry. Personal names are discarded on parse."""

    model_config = ConfigDict(frozen=True)
    cid: int
    callsign: str = Field(min_length=1, max_length=16)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    altitude: int
    groundspeed: int
    heading: int = Field(ge=0, le=360)
    flight_plan: FiledPlan | None = None
    last_updated: AwareDatetime | None = None


class _General(BaseModel):
    model_config = ConfigDict(frozen=True)
    update_timestamp: AwareDatetime


class VatsimSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)
    general: _General
    pilots: tuple[VatsimPilot, ...]

    def find(self, cid: int | None, callsign: str | None) -> VatsimPilot | None:
        if cid is not None:
            return next((pilot for pilot in self.pilots if pilot.cid == cid), None)
        matches = [
            pilot for pilot in self.pilots if pilot.callsign.upper() == (callsign or "").upper()
        ]
        return matches[0] if len(matches) == 1 else None


@dataclass(frozen=True)
class _Fixture:
    def sample(self, now: datetime) -> VatsimSnapshot:
        return VatsimSnapshot(
            general=_General(update_timestamp=now),
            pilots=(
                VatsimPilot(
                    cid=42,
                    callsign="PIX214",
                    latitude=49.3,
                    longitude=-2.3,
                    altitude=4000,
                    groundspeed=190,
                    heading=280,
                    flight_plan=FiledPlan(departure="EGJJ", arrival="EGJB", route="PIXEL HUBSY"),
                ),
            ),
        )


class VatsimFeed(Provider[VatsimSnapshot]):
    id = VATSIM
    source = "VATSIM"
    refresh_interval = min_request_interval = timedelta(seconds=60)
    stale_after = timedelta(minutes=3)
    backoff_base = timedelta(seconds=60)

    async def fetch(self, client: httpx.AsyncClient) -> VatsimSnapshot:
        return await get_json(client, URL, VatsimSnapshot, max_bytes=MAX_BYTES)

    def simulated(self) -> _Fixture:
        return _Fixture()
