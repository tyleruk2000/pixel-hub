"""Virtual time, a scripted HTTP API and a small example provider (test-only)."""

from __future__ import annotations

import asyncio
import heapq
import itertools
from collections.abc import Awaitable, Callable, Hashable
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import BaseModel, ConfigDict

from pixelhub.providers import Provider, get_json

T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


async def settle(rounds: int = 50) -> None:
    """Let every ready task run; no real time passes."""
    for _ in range(rounds):
        await asyncio.sleep(0)


class FakeClock:
    """Time moves only in ``advance``; sleepers wake in deadline order."""

    def __init__(self, start: datetime = T0) -> None:
        self._now = start
        self._sleepers: list[tuple[datetime, int, asyncio.Future[None]]] = []
        self._seq = itertools.count()

    def now(self) -> datetime:
        return self._now

    def elapsed(self) -> float:
        return (self._now - T0).total_seconds()

    async def sleep_until(self, deadline: datetime) -> None:
        if deadline <= self._now:
            await asyncio.sleep(0)
            return
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        heapq.heappush(self._sleepers, (deadline, next(self._seq), future))
        await future

    async def advance(self, seconds: float) -> None:
        target = self._now + timedelta(seconds=seconds)
        await settle()
        while self._sleepers and self._sleepers[0][0] <= target:
            deadline, _, future = heapq.heappop(self._sleepers)
            if future.done():
                continue  # its sleeper was cancelled
            self._now = max(self._now, deadline)
            future.set_result(None)
            await settle()
        self._now = target
        await settle()


Responder = Callable[[httpx.Request], httpx.Response | Awaitable[httpx.Response]]


def reading(
    temperature: float = 20.0,
    condition: str = "sunny",
    *,
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    return httpx.Response(
        status, json={"temperature_c": temperature, "condition": condition}, headers=headers
    )


async def hang(_request: httpx.Request) -> httpx.Response:
    await asyncio.Event().wait()
    raise AssertionError("unreachable")


class FakeAPI:
    """Records each request with the virtual time it arrived at."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.requests: list[tuple[float, httpx.Request]] = []
        self.responder: Responder = lambda _request: reading()

    @property
    def times(self) -> list[float]:
        return [t for t, _ in self.requests]

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((self.clock.elapsed(), request))
        result = self.responder(request)
        if isinstance(result, httpx.Response):
            return result
        return await result

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)


class Reading(BaseModel):
    model_config = ConfigDict(frozen=True)

    temperature_c: float
    condition: str


class SimulatedWeather:
    def sample(self, now: datetime) -> Reading:
        return Reading(temperature_c=10.0 + now.hour % 12, condition="simulated")


class ExampleWeather(Provider[Reading]):
    """Example provider: not a real integration."""

    id = "example-weather"
    refresh_interval = timedelta(minutes=10)
    stale_after = timedelta(minutes=30)
    source = "weather.example.test"
    url = "https://weather.example.test/v1/current"

    def __init__(self, latitude: float, longitude: float, api_key: str = "secret-key") -> None:
        self.latitude = latitude
        self.longitude = longitude
        self.api_key = api_key

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (round(self.latitude, 2), round(self.longitude, 2))

    async def fetch(self, client: httpx.AsyncClient) -> Reading:
        query: dict[str, str | float] = {
            "lat": self.latitude,
            "lon": self.longitude,
            "key": self.api_key,
        }
        return await get_json(client, self.url, Reading, params=query)

    def simulated(self) -> SimulatedWeather:
        return SimulatedWeather()
