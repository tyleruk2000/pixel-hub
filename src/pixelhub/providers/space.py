"""Public launch schedule and global OVATION grid. See docs/space.md."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Self

from pydantic import AwareDatetime, BaseModel, Field, StrictInt

from pixelhub.providers.base import Provider, get_json

if TYPE_CHECKING:
    import httpx


class _Label(BaseModel):
    abbrev: str


class _Entry(BaseModel):
    name: str
    status: _Label | None = None
    net: AwareDatetime | None = None
    net_precision: _Label | None = None


class _Upcoming(BaseModel):
    results: list[_Entry]


@dataclass(frozen=True, slots=True)
class Launch:
    name: str
    status: str | None
    net: datetime | None
    precision: str | None

    @property
    def timed(self) -> bool:
        return self.net is not None and self.status == "Go" and self.precision in {"MIN", "SEC"}

    def remaining(self, now: datetime) -> int | None:
        if self.timed and self.net and self.net > now:
            return math.ceil((self.net - now).total_seconds() / 60)
        return None


Schedule = tuple[Launch, ...]


class LaunchProvider(Provider[Schedule]):
    id = "launch-library"
    source = "The Space Devs"
    refresh_interval = timedelta(minutes=10)
    min_request_interval = timedelta(minutes=5)
    stale_after = timedelta(minutes=30)
    backoff_base = timedelta(minutes=5)

    async def fetch(self, client: httpx.AsyncClient) -> Schedule:
        feed = await get_json(
            client,
            "https://ll.thespacedevs.com/2.3.0/launches/upcoming/",
            _Upcoming,
            params={"format": "json", "mode": "list", "limit": 5},
        )
        return tuple(
            Launch(
                " ".join(r.name.split())[:180],
                r.status.abbrev if r.status else None,
                r.net,
                r.net_precision.abbrev if r.net_precision else None,
            )
            for r in feed.results[:5]
        )

    def simulated(self) -> Self:
        return self

    def sample(self, now: datetime) -> Schedule:
        t = now.replace(minute=0, second=0, microsecond=0)
        return (
            Launch("Meridian 4 | Polar Scout", "Go", t + timedelta(hours=3, minutes=42), "MIN"),
            Launch("Arrow 2 | Relay 19", "Go", t + timedelta(days=1, hours=8, minutes=5), "MIN"),
            Launch("Horizon | Lunar Sounder", "TBD", t + timedelta(days=3), "DAY"),
            Launch("Lift 7 | Pathfinder", "Go", t + timedelta(days=5, hours=1, minutes=15), "MIN"),
        )


Longitude = Annotated[StrictInt, Field(ge=0, lt=360)]
Latitude = Annotated[StrictInt, Field(ge=-90, le=90)]
Score = Annotated[StrictInt, Field(ge=0, le=100)]
_MISSING = 255
_CELLS = 360 * 181


class _Ovation(BaseModel):
    observation: AwareDatetime = Field(alias="Observation Time")
    forecast: AwareDatetime = Field(alias="Forecast Time")
    coordinates: list[tuple[Longitude, Latitude, Score]] = Field(min_length=1, max_length=_CELLS)


@dataclass(frozen=True, slots=True)
class AuroraGrid:
    observation: datetime
    forecast: datetime
    cells: bytes

    def at(self, latitude: float, longitude: float) -> int | None:
        """Nearest one-degree cell. Negative longitudes wrap around the Greenwich meridian."""
        if not -90 <= latitude <= 90:  # noqa: PLR2004
            return None
        score = self.cells[(round(latitude) + 90) * 360 + round(longitude) % 360]
        return None if score == _MISSING else score


class AuroraProvider(Provider[AuroraGrid]):
    id = "noaa-ovation"
    source = "NOAA SWPC"
    refresh_interval = timedelta(minutes=10)
    min_request_interval = timedelta(minutes=5)
    stale_after = timedelta(minutes=30)
    backoff_base = timedelta(minutes=5)

    async def fetch(self, client: httpx.AsyncClient) -> AuroraGrid:
        feed = await get_json(
            client,
            "https://services.swpc.noaa.gov/json/ovation_aurora_latest.json",
            _Ovation,
            max_bytes=2_000_000,
        )
        cells = bytearray([_MISSING]) * _CELLS
        for lon, lat, value in feed.coordinates:
            cells[(lat + 90) * 360 + lon] = value
        return AuroraGrid(feed.observation, feed.forecast, bytes(cells))

    def simulated(self) -> Self:
        return self

    def sample(self, now: datetime) -> AuroraGrid:
        cells = b"".join(
            bytes([max(0, 68 - abs(68 - abs(lat)) * 7)]) * 360 for lat in range(-90, 91)
        )
        return AuroraGrid(now - timedelta(minutes=5), now + timedelta(minutes=37), cells)
