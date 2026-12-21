"""Session timing from OpenF1 (``https://api.openf1.org/v1``).

* **Historical sessions** (2023 onwards) are free and need no account: 3 requests/s,
  30/minute. ``OpenF1Session`` fetches one session's timing once (about ten
  requests, paced) and ``OpenF1Cars`` its car locations in two-minute windows,
  resampled to one point per second per car.
* **Live timing requires a paid OpenF1 subscription.** ``OpenF1Live`` logs in with
  the owner's own OpenF1 username and password (OAuth2 password grant at
  ``/token``, bearer token valid one hour) and polls the current session. It is
  implemented from OpenF1's documentation and tested against recorded responses
  only: it has not been run against the paid service.

OpenF1 answers ``404 {"detail": "No results found."}`` for an empty result; that
is an empty list here. Data is unofficial and for non-commercial use; see
docs/data-sources.md.
"""

from __future__ import annotations

import asyncio
import gzip
import json
from collections.abc import Callable, Hashable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import cache
from importlib import resources
from typing import TYPE_CHECKING, Literal, TypeVar

from pydantic import BaseModel, TypeAdapter

from pixelhub.providers.base import Provider
from pixelhub.providers.f1.recording import (
    CarPositions,
    Recording,
    SessionPayload,
    WireDriver,
    WireInterval,
    WireLap,
    WireLocation,
    WireMessage,
    WirePit,
    WirePosition,
    WireResult,
    WireSession,
    WireStint,
    build_recording,
    from_compact,
    resample_locations,
    session_window,
)
from pixelhub.providers.netguard import read_limited

if TYPE_CHECKING:
    import httpx

BASE = "https://api.openf1.org/v1"
TOKEN_URL = "https://api.openf1.org/token"  # noqa: S105 - a URL
ATTRIBUTION = "Timing data: OpenF1 (unofficial, openf1.org)"
ATTRIBUTION_URL = "https://openf1.org/"
FIRST_YEAR = 2023
"""OpenF1 has historical data from the 2023 season."""
MAX_BYTES = 4_000_000
"""Per response; the largest (a race's laps, a two-minute location window) are ~1 MB."""
INTERVAL_WINDOW = timedelta(minutes=30)
CAR_WINDOW = timedelta(minutes=2)
CAR_STEP = 1.0
"""Seconds between resampled car locations."""
SECRET_USERNAME = "openf1_username"  # noqa: S105 - the name of a stored secret
SECRET_PASSWORD = "openf1_password"  # noqa: S105 - the name of a stored secret

SessionKind = Literal["Race", "Sprint"]
ModelT = TypeVar("ModelT", bound=BaseModel)


class OpenF1Error(Exception):
    """A request OpenF1 could not answer (message is short and safe to show)."""


class OpenF1AuthError(OpenF1Error):
    """The OpenF1 login was rejected, or the account has no live access."""


@dataclass(frozen=True, slots=True)
class SessionSpec:
    """Which session to replay: a season and round, or the latest completed one."""

    year: int | None = None
    round: int | None = None
    """Championship round (1-based, cancelled races skipped); None with ``year`` = latest."""
    kind: SessionKind = "Race"

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.year, self.round, self.kind)


# -- requests ------------------------------------------------------------------------------


class Pacer:
    """Spaces requests to stay under OpenF1's 3/s and 30/min limits (real time)."""

    def __init__(self, interval: float) -> None:
        self.interval = interval
        self.requests = 0
        self.bytes = 0

    async def wait(self) -> None:
        if self.requests and self.interval > 0:
            await asyncio.sleep(self.interval)
        self.requests += 1


def _date(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")


async def get_records(
    client: httpx.AsyncClient,
    endpoint: str,
    model: type[ModelT],
    query: str,
    *,
    pacer: Pacer,
    token: str | None = None,
) -> list[ModelT]:
    """GET ``/v1/<endpoint>?<query>`` as a list of ``model``.

    ``query`` is sent verbatim: OpenF1 filters such as ``date>=...`` must not be
    percent-encoded.
    """
    await pacer.wait()
    headers = {"Accept": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    url = f"{BASE}/{endpoint}?{query}"
    async with client.stream("GET", url, headers=headers) as response:
        if response.status_code == 404:  # noqa: PLR2004 - OpenF1's "No results found."
            await response.aread()
            return []
        if response.status_code in (401, 403):
            await response.aread()
            raise OpenF1AuthError(f"OpenF1 refused access (HTTP {response.status_code})")
        response.raise_for_status()
        body = await read_limited(response, MAX_BYTES)
    pacer.bytes += len(body)
    return TypeAdapter(list[model]).validate_json(body)  # type: ignore[valid-type]


async def resolve_session(
    client: httpx.AsyncClient, spec: SessionSpec, now: datetime, pacer: Pacer
) -> WireSession:
    """The OpenF1 session for ``spec``; "latest" means the last one that ended an hour ago."""
    years = [spec.year] if spec.year is not None else [now.year, now.year - 1]
    for year in years:
        races = await get_records(
            client, "sessions", WireSession, f"year={year}&session_name=Race", pacer=pacer
        )
        races = sorted((s for s in races if not s.is_cancelled), key=lambda s: s.date_start)
        if spec.round is not None:
            if not 1 <= spec.round <= len(races):
                raise OpenF1Error(f"no round {spec.round} in {year}")
            meetings = [races[spec.round - 1]]
        else:
            meetings = races[::-1]
        for race in meetings:
            if spec.kind == "Race":
                candidate: WireSession | None = race
            else:
                sprints = await get_records(
                    client,
                    "sessions",
                    WireSession,
                    f"meeting_key={race.meeting_key}&session_name=Sprint",
                    pacer=pacer,
                )
                candidate = sprints[0] if sprints else None
            if candidate is None:
                if spec.round is not None:
                    raise OpenF1Error(f"no sprint in round {spec.round}")
                continue
            if candidate.date_end + timedelta(hours=1) <= now:
                return candidate
            if spec.round is not None:
                raise OpenF1Error("that session has not finished yet")
    raise OpenF1Error("no completed session found")


class _Meeting(BaseModel):
    meeting_name: str = ""


async def fetch_payload(
    client: httpx.AsyncClient, session: WireSession, pacer: Pacer, token: str | None = None
) -> SessionPayload:
    """Every record a recording needs, fetched one endpoint at a time."""
    key = f"session_key={session.session_key}"

    async def get(endpoint: str, model: type[ModelT], extra: str = "") -> list[ModelT]:
        return await get_records(client, endpoint, model, key + extra, pacer=pacer, token=token)

    meetings = await get_records(
        client, "meetings", _Meeting, f"meeting_key={session.meeting_key}", pacer=pacer, token=token
    )
    messages = await get("race_control", WireMessage)
    origin, _start, end = session_window(session, messages)
    intervals: list[WireInterval] = []
    since = origin
    while since < end:
        until = min(since + INTERVAL_WINDOW, end)
        intervals += await get(
            "intervals", WireInterval, f"&date>={_date(since)}&date<{_date(until)}"
        )
        since = until
    return SessionPayload(
        session=session,
        meeting_name=meetings[0].meeting_name if meetings else session.circuit_short_name,
        drivers=await get("drivers", WireDriver),
        positions=await get("position", WirePosition),
        intervals=intervals,
        laps=await get("laps", WireLap),
        stints=await get("stints", WireStint),
        pits=await get("pit", WirePit),
        messages=messages,
        results=await get("session_result", WireResult),
    )


async def fetch_cars(client: httpx.AsyncClient, session: WireSession, pacer: Pacer) -> CarPositions:
    """Car locations from start to finish, two minutes per request, one point per second."""
    key = f"session_key={session.session_key}"
    messages = await get_records(client, "race_control", WireMessage, key, pacer=pacer)
    origin, start, end = session_window(session, messages)
    t0 = (start - origin).total_seconds() - CAR_STEP * 30
    count = int(((end - origin).total_seconds() - t0) / CAR_STEP) + 1
    grids: dict[int, bytearray] = {}
    since = origin + timedelta(seconds=t0)
    while since < end:
        until = min(since + CAR_WINDOW, end)
        samples = await get_records(
            client,
            "location",
            WireLocation,
            f"{key}&date>={_date(since)}&date<{_date(until)}",
            pacer=pacer,
        )
        for number, packed in resample_locations(samples, origin, t0, CAR_STEP, count).items():
            grids[number] = _merge(grids.get(number), packed)
        del samples  # one window at a time keeps peak memory to a few MB
        since = until
    return CarPositions(
        session_key=session.session_key,
        origin=origin,
        t0=t0,
        step=CAR_STEP,
        points=tuple((n, bytes(g)) for n, g in sorted(grids.items())),
    )


def _merge(into: bytearray | None, packed: bytes) -> bytearray:
    """Overlay the known points of ``packed`` (4 bytes each) onto ``into``."""
    if into is None:
        return bytearray(packed)
    missing = b"\x00\x80\x00\x80"  # MISSING_XY twice, little-endian int16
    for i in range(0, len(packed), 4):
        if packed[i : i + 4] != missing:
            into[i : i + 4] = packed[i : i + 4]
    return into


# -- the bundled simulation ----------------------------------------------------------------

SIM_SESSION = "data/session_sim.json.gz"


@cache
def recorded_session() -> tuple[Recording, CarPositions | None]:
    """The bundled, trimmed 2026 Las Vegas Grand Prix (OpenF1 data, SIM-labelled)."""
    raw = resources.files("pixelhub.providers.f1").joinpath(SIM_SESSION).read_bytes()
    return from_compact(json.loads(gzip.decompress(raw)))


class SimulatedSession:
    def sample(self, now: datetime) -> Recording:
        del now
        return recorded_session()[0]


class SimulatedCars:
    def sample(self, now: datetime) -> CarPositions:
        del now
        cars = recorded_session()[1]
        if cars is None:
            raise OpenF1Error("the bundled session has no car positions")
        return cars


class SimulatedLive:
    """The bundled race looping in real time, as if it were live now."""

    def sample(self, now: datetime) -> Recording:
        rec = recorded_session()[0]
        length = timedelta(seconds=rec.end)
        lap = (now - datetime(2026, 1, 1, tzinfo=UTC)) % length
        return replace(rec, origin=now - lap)


# -- providers -----------------------------------------------------------------------------


def _system_now() -> datetime:
    return datetime.now(UTC)


class OpenF1Session(Provider[Recording]):
    """One historical session's timing, fetched once (the cache keeps it for a day)."""

    id = "openf1"
    refresh_interval = timedelta(hours=12)
    stale_after = timedelta(days=365)
    """Historical data does not go stale."""
    timeout = timedelta(minutes=3)
    backoff_base = timedelta(seconds=60)
    min_request_interval = timedelta(seconds=10)
    source = "api.openf1.org"
    pause = 2.2
    """Seconds between requests: under 30 per minute."""

    def __init__(self, spec: SessionSpec, now: Callable[[], datetime] = _system_now) -> None:
        self.spec = spec
        self._now = now
        self.last_pacer: Pacer | None = None

    @property
    def params(self) -> tuple[Hashable, ...]:
        return self.spec.params

    async def fetch(self, client: httpx.AsyncClient) -> Recording:
        pacer = self.last_pacer = Pacer(self.pause)
        session = await resolve_session(client, self.spec, self._now(), pacer)
        return build_recording(await fetch_payload(client, session, pacer))

    def simulated(self) -> SimulatedSession:
        return SimulatedSession()


class OpenF1Cars(Provider[CarPositions]):
    """Car locations for the circuit map: ~45 requests for a race, a few minutes."""

    id = "openf1-cars"
    refresh_interval = timedelta(hours=12)
    stale_after = timedelta(days=365)
    timeout = timedelta(minutes=10)
    backoff_base = timedelta(minutes=2)
    min_request_interval = timedelta(seconds=10)
    source = "api.openf1.org"
    pause = 2.2

    def __init__(self, spec: SessionSpec, now: Callable[[], datetime] = _system_now) -> None:
        self.spec = spec
        self._now = now
        self.last_pacer: Pacer | None = None

    @property
    def params(self) -> tuple[Hashable, ...]:
        return self.spec.params

    async def fetch(self, client: httpx.AsyncClient) -> CarPositions:
        pacer = self.last_pacer = Pacer(self.pause)
        session = await resolve_session(client, self.spec, self._now(), pacer)
        return await fetch_cars(client, session, pacer)

    def simulated(self) -> SimulatedCars:
        return SimulatedCars()


@dataclass(slots=True)
class _LiveState:
    """What the live provider has received so far for the current session."""

    session: WireSession
    meeting_name: str
    drivers: list[WireDriver]
    since: datetime | None = None
    messages: list[WireMessage] = field(default_factory=list)
    positions: list[WirePosition] = field(default_factory=list)
    intervals: list[WireInterval] = field(default_factory=list)
    pits: list[WirePit] = field(default_factory=list)
    laps: list[WireLap] = field(default_factory=list)


class _Token(BaseModel):
    access_token: str
    expires_in: int | str = 3600


class OpenF1Live(Provider[Recording]):
    """The current session, polled with the owner's paid OpenF1 account.

    **Requires a paid OpenF1 subscription.** Unverified against the real service.
    Credentials are kept out of ``params`` (and so out of status keys and logs).
    """

    id = "openf1-live"
    refresh_interval = timedelta(seconds=10)
    stale_after = timedelta(seconds=60)
    timeout = timedelta(seconds=60)
    backoff_base = timedelta(seconds=30)
    source = "api.openf1.org"
    pause = 0.2
    """Sponsor tier: 6 requests/s, 60/min. One poll is 6 requests every 10 s."""

    def __init__(
        self, username: str | None, password: str | None, now: Callable[[], datetime] = _system_now
    ) -> None:
        self._username = username
        self._password = password
        self._now = now
        self._token: str | None = None
        self._token_expires = datetime.min.replace(tzinfo=UTC)
        self._live: _LiveState | None = None

    async def _login(self, client: httpx.AsyncClient) -> str:
        if not self._username or not self._password:
            raise OpenF1AuthError("A login is required for live OpenF1 timing")
        if self._token is not None and self._now() < self._token_expires:
            return self._token
        response = await client.post(
            TOKEN_URL,
            data={"username": self._username, "password": self._password},
            headers={"Accept": "application/json"},
        )
        if response.status_code in (400, 401, 403):
            raise OpenF1AuthError("OpenF1 login rejected")
        response.raise_for_status()
        token = _Token.model_validate_json(response.content)
        lifetime = int(token.expires_in)
        self._token = token.access_token
        self._token_expires = self._now() + timedelta(seconds=max(60, lifetime - 120))
        return token.access_token

    async def fetch(self, client: httpx.AsyncClient) -> Recording:
        token = await self._login(client)
        try:
            return await self._poll(client, token, Pacer(self.pause))
        except OpenF1AuthError:
            self._token = None  # log in again next time; the error is reported meanwhile
            raise

    async def _poll(self, client: httpx.AsyncClient, token: str, pacer: Pacer) -> Recording:
        """Fetch only what is new since the last poll (6 requests once under way)."""

        async def get(endpoint: str, model: type[ModelT], query: str) -> list[ModelT]:
            return await get_records(client, endpoint, model, query, pacer=pacer, token=token)

        live = self._live
        if live is None or self._now() >= live.session.date_end + timedelta(minutes=30):
            sessions = await get("sessions", WireSession, "session_key=latest")
            if not sessions:
                raise OpenF1Error("no current session")
            session = sessions[0]
            if live is None or live.session.session_key != session.session_key:
                key = f"session_key={session.session_key}"
                meetings = await get("meetings", _Meeting, f"meeting_key={session.meeting_key}")
                name = meetings[0].meeting_name if meetings else session.circuit_short_name
                live = self._live = _LiveState(session, name, await get("drivers", WireDriver, key))
        key = f"session_key={live.session.session_key}"
        since = f"&date>{_date(live.since)}" if live.since else ""
        lap_from = max((lap.lap_number for lap in live.laps), default=1)
        live.messages += await get("race_control", WireMessage, key + since)
        live.positions += await get("position", WirePosition, key + since)
        live.intervals += await get("intervals", WireInterval, key + since)
        live.pits += await get("pit", WirePit, key + since)
        new_laps = await get("laps", WireLap, f"{key}&lap_number>={lap_from}")
        live.laps = [lap for lap in live.laps if lap.lap_number < lap_from] + new_laps
        stints = await get("stints", WireStint, key)
        latest = [r.date for r in (*live.positions[-1:], *live.intervals[-1:])]
        live.since = max(latest, default=live.since)
        return build_recording(
            SessionPayload(
                session=live.session,
                meeting_name=live.meeting_name,
                drivers=live.drivers,
                positions=live.positions,
                intervals=live.intervals,
                laps=live.laps,
                stints=stints,
                pits=live.pits,
                messages=live.messages,
                results=(),
            )
        )

    def simulated(self) -> SimulatedLive:
        return SimulatedLive()
