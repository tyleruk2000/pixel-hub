"""The Home Assistant connection: WebSocket state subscriptions, REST for the rest.

Protocol (verified against developers.home-assistant.io, "WebSocket API"):
``auth_required`` -> ``{"type": "auth", "access_token": ...}`` -> ``auth_ok`` or
``auth_invalid``; then commands with increasing ``id``. We send
``subscribe_entities`` with ``entity_ids`` limited to the entities apps use, and
receive compressed states: ``a`` (added: ``s`` state, ``a`` attributes, ``lc``
last changed, ``lu`` last updated), ``c`` (changed: ``+`` merged in, ``-``
attribute names removed) and ``r`` (removed). ``ping``/``pong`` every 30 s
proves the link; every pong re-stamps the watched states, so a value that has
not changed for hours is still fresh while the connection is alive, and goes
stale only after the link is lost.

If the WebSocket cannot be used (twice in a row, not an authentication
failure) but REST answers, the watched entities are polled with
``GET /api/states/<entity_id>`` every ``POLL_S`` for ``POLL_PERIOD`` and the
WebSocket is tried again. The token is only ever sent to Home Assistant; it is
not part of any status, key or log line.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import time
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import httpx
from pydantic import BaseModel, ConfigDict

from pixelhub.integrations.homeassistant.ws import WebSocket
from pixelhub.integrations.simulated import SimulatedEntity
from pixelhub.providers import PushProvider, PushSink
from pixelhub.providers.manager import backoff_delay, describe_error
from pixelhub.providers.netguard import (
    Resolver,
    guarded_client,
    read_limited,
    system_resolver,
)
from pixelhub.sdk.sources import HOME_ASSISTANT

if TYPE_CHECKING:
    from collections.abc import Awaitable

    from pydantic import JsonValue

    from pixelhub.integrations.settings import HomeAssistantSettings

log = logging.getLogger(__name__)

PING_S = 30.0
PONG_TIMEOUT = 10.0
POLL_S = 30.0
POLL_PERIOD = 600.0
MAX_POLLED = 50
BACKOFF_BASE = timedelta(seconds=2)
BACKOFF_MAX = timedelta(minutes=2)
ENTITY_LIST_BYTES = 8_000_000
ENTITY_CACHE_S = 60.0
MAX_LISTED = 50

StateCallback = Callable[["JsonValue", datetime], None]


class HaLink(StrEnum):
    DISABLED = "disabled"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    POLLING = "polling"
    """WebSocket unavailable: polling the REST API."""
    ERROR = "error"


class HaStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: HaLink
    url: str | None
    version: str | None
    last_error: str | None
    connected_since: datetime | None
    watched: int


class EntityInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    entity_id: str
    name: str
    state: str
    unit: str | None


class AuthInvalidError(PermissionError):
    """Home Assistant rejected the token."""


@dataclass(frozen=True, slots=True)
class TestResult:
    ok: bool
    message: str
    version: str | None = None


def full_state(compressed: dict[str, Any]) -> dict[str, JsonValue]:
    """A compressed ``subscribe_entities`` state as ``{"state", "attributes", "last_changed"}``."""
    changed = compressed.get("lc")
    when = (
        datetime.fromtimestamp(changed, UTC).isoformat()
        if isinstance(changed, int | float)
        else None
    )
    attributes = compressed.get("a")
    return {
        "state": str(compressed.get("s", "")),
        "attributes": attributes if isinstance(attributes, dict) else {},
        "last_changed": when,
    }


def rest_state(raw: dict[str, Any]) -> dict[str, JsonValue]:
    attributes = raw.get("attributes")
    return {
        "state": str(raw.get("state", "")),
        "attributes": attributes if isinstance(attributes, dict) else {},
        "last_changed": raw.get("last_changed")
        if isinstance(raw.get("last_changed"), str)
        else None,
    }


def ws_url(base: str) -> str:
    scheme, rest = base.split("://", 1)
    return f"{'wss' if scheme == 'https' else 'ws'}://{rest}/api/websocket"


class HomeAssistant:
    def __init__(
        self,
        *,
        now: Callable[[], datetime],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: Callable[[], float] = random.random,
        resolver: Resolver = system_resolver,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._now = now
        self._sleep = sleep
        self._rng = rng
        self._resolver = resolver
        self._transport = transport
        self._connection: tuple[HomeAssistantSettings, str] | None = None
        self._task: asyncio.Task[None] | None = None
        self._link = HaLink.DISABLED
        self._error: str | None = None
        self._version: str | None = None
        self._since: datetime | None = None
        self._watchers: dict[str, list[StateCallback]] = {}
        self._states: dict[str, dict[str, JsonValue]] = {}
        self._dirty = asyncio.Event()
        self._changed = asyncio.Event()
        self._entities: tuple[float, list[EntityInfo]] | None = None

    # -- lifecycle -----------------------------------------------------------------------

    @property
    def connected(self) -> bool:
        return self._link in (HaLink.CONNECTED, HaLink.POLLING)

    async def configure(self, connection: tuple[HomeAssistantSettings, str] | None) -> None:
        if connection == self._connection and (connection is None or self._task is not None):
            return
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._connection = connection
        self._entities = None
        self._states.clear()
        if connection is None:
            self._set(HaLink.DISABLED, None)
            return
        self._task = asyncio.create_task(self._supervise(*connection), name="pixelhub-ha")

    def status(self) -> HaStatus:
        return HaStatus(
            state=self._link,
            url=self._connection[0].url if self._connection else None,
            version=self._version,
            last_error=self._error,
            connected_since=self._since,
            watched=len(self._watchers),
        )

    async def changed(self) -> None:
        await self._changed.wait()

    def _set(self, link: HaLink, error: str | None) -> None:
        if link in (HaLink.CONNECTED, HaLink.POLLING) and self._link != link:
            self._since = self._now()
        elif link not in (HaLink.CONNECTED, HaLink.POLLING):
            self._since = None
        self._link = link
        self._error = error
        self._changed.set()
        self._changed = asyncio.Event()

    # -- watching ------------------------------------------------------------------------

    def watch(self, entity_id: str, callback: StateCallback) -> Callable[[], None]:
        callbacks = self._watchers.setdefault(entity_id, [])
        callbacks.append(callback)
        if len(callbacks) == 1:
            self._dirty.set()
        if (state := self._states.get(entity_id)) is not None:
            callback(state, self._now())

        def remove() -> None:
            if callback in callbacks:
                callbacks.remove(callback)
            if not callbacks and self._watchers.get(entity_id) is callbacks:
                del self._watchers[entity_id]
                self._states.pop(entity_id, None)
                self._dirty.set()

        return remove

    def _publish(self, entity_id: str, state: dict[str, JsonValue], at: datetime) -> None:
        self._states[entity_id] = state
        for callback in list(self._watchers.get(entity_id, ())):
            try:
                callback(state, at)
            except Exception:
                log.exception("Home Assistant watcher for %s failed", entity_id)

    # -- connection ----------------------------------------------------------------------

    def _client(self, settings: HomeAssistantSettings, token: str) -> httpx.AsyncClient:
        inner = self._transport or httpx.AsyncHTTPTransport(retries=0, verify=settings.verify_tls)
        client = guarded_client(
            allow_private=settings.allow_private, resolver=self._resolver, inner=inner
        )
        client.headers["Authorization"] = f"Bearer {token}"
        return client

    async def _supervise(self, settings: HomeAssistantSettings, token: str) -> None:
        failures = 0
        ws_failures = 0
        while True:
            self._set(HaLink.CONNECTING, self._error)
            try:
                await self._ws_session(settings, token)
            except asyncio.CancelledError:
                raise
            except AuthInvalidError as exc:
                failures += 1
                self._set(HaLink.ERROR, str(exc))
            except Exception as exc:  # noqa: BLE001 - reported, then retried or polled
                failures += 1
                ws_failures += 1
                self._set(HaLink.ERROR, describe_error(exc))
                if ws_failures >= 2:  # noqa: PLR2004
                    with contextlib.suppress(Exception):
                        await self._poll_session(settings, token)
                        ws_failures = 0
            delay = backoff_delay(failures or 1, BACKOFF_BASE, BACKOFF_MAX, self._rng())
            log.warning("Home Assistant: %s; retrying in %.0fs", self._error, delay.total_seconds())
            await self._sleep(delay.total_seconds())

    async def _ws_session(self, settings: HomeAssistantSettings, token: str) -> None:
        socket = await WebSocket.connect(
            ws_url(settings.url),
            allow_private=settings.allow_private,
            verify_tls=settings.verify_tls,
            resolver=self._resolver,
        )
        try:
            hello = await asyncio.wait_for(socket.recv(), PONG_TIMEOUT)
            if not isinstance(hello, dict) or hello.get("type") != "auth_required":
                raise ConnectionError("not a Home Assistant WebSocket")
            await socket.send({"type": "auth", "access_token": token})
            answer = await asyncio.wait_for(socket.recv(), PONG_TIMEOUT)
            if not isinstance(answer, dict) or answer.get("type") != "auth_ok":
                message = answer.get("message") if isinstance(answer, dict) else None
                raise AuthInvalidError(f"access token rejected: {message or 'auth_invalid'}")
            version = answer.get("ha_version")
            self._version = version if isinstance(version, str) else None
            self._set(HaLink.CONNECTED, None)
            self._dirty.set()  # (re)subscribe to whatever is watched now
            log.info("Home Assistant %s connected", self._version or "")
            await _Session(self, socket).run()
        finally:
            await socket.close()

    async def _poll_session(self, settings: HomeAssistantSettings, token: str) -> None:
        """REST fallback: raises at once if REST does not work either."""
        async with self._client(settings, token) as client:
            response = await client.get(f"{settings.url}/api/")
            response.raise_for_status()
            self._set(HaLink.POLLING, "WebSocket unavailable; polling every 30 s")
            ended = time.monotonic() + POLL_PERIOD
            while time.monotonic() < ended:
                for entity_id in list(self._watchers)[:MAX_POLLED]:
                    reply = await client.get(f"{settings.url}/api/states/{entity_id}")
                    if reply.status_code == 404:  # noqa: PLR2004
                        continue
                    reply.raise_for_status()
                    raw = reply.json()
                    if isinstance(raw, dict):
                        self._publish(entity_id, rest_state(raw), self._now())
                await self._sleep(POLL_S)

    # -- REST helpers for the UI ---------------------------------------------------------

    async def test(self, settings: HomeAssistantSettings, token: str) -> TestResult:
        try:
            async with self._client(settings, token) as client:
                response = await client.get(f"{settings.url}/api/config")
                if response.status_code == 401:  # noqa: PLR2004
                    return TestResult(ok=False, message="the access token was rejected")
                response.raise_for_status()
                body = response.json()
        except Exception as exc:  # noqa: BLE001 - reported to the owner
            return TestResult(ok=False, message=describe_error(exc))
        version = body.get("version") if isinstance(body, dict) else None
        name = body.get("location_name") if isinstance(body, dict) else None
        label = f"{name} " if isinstance(name, str) and name else ""
        return TestResult(
            ok=True,
            message=f"connected to {label}(Home Assistant {version or '?'})".strip(),
            version=version if isinstance(version, str) else None,
        )

    async def state(self, entity_id: str) -> dict[str, JsonValue] | None:
        """The watched state if there is one, else one REST read (for previews)."""
        if (state := self._states.get(entity_id)) is not None:
            return state
        if self._connection is None:
            return None
        settings, token = self._connection
        try:
            async with self._client(settings, token) as client:
                reply = await client.get(f"{settings.url}/api/states/{entity_id}")
                if reply.status_code == 404:  # noqa: PLR2004
                    return None
                reply.raise_for_status()
                raw = reply.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ConnectionError(describe_error(exc)) from exc
        return rest_state(raw) if isinstance(raw, dict) else None

    async def entities(self, query: str = "") -> list[EntityInfo]:
        """Entities matching ``query`` (id or friendly name), for the picker; cached."""
        if self._connection is None:
            return []
        cached = self._entities
        if cached is None or time.monotonic() - cached[0] > ENTITY_CACHE_S:
            settings, token = self._connection
            async with (
                self._client(settings, token) as client,
                client.stream("GET", f"{settings.url}/api/states") as response,
            ):
                response.raise_for_status()
                body = await read_limited(response, ENTITY_LIST_BYTES)
            listed = _entity_infos(httpx.Response(200, content=body).json())
            self._entities = cached = (time.monotonic(), listed)
        needle = query.strip().lower()
        matches = [
            e for e in cached[1] if not needle or needle in e.entity_id or needle in e.name.lower()
        ]
        return matches[:MAX_LISTED]


def _entity_infos(raw: object) -> list[EntityInfo]:
    out: list[EntityInfo] = []
    if not isinstance(raw, list):
        return out
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("entity_id"), str):
            continue
        raw_attributes = item.get("attributes")
        attributes: dict[str, Any] = raw_attributes if isinstance(raw_attributes, dict) else {}
        name = attributes.get("friendly_name")
        unit = attributes.get("unit_of_measurement")
        out.append(
            EntityInfo(
                entity_id=item["entity_id"],
                name=name if isinstance(name, str) else item["entity_id"],
                state=str(item.get("state", ""))[:64],
                unit=unit if isinstance(unit, str) else None,
            )
        )
    out.sort(key=lambda e: e.entity_id)
    return out


class _Session:
    """One authenticated WebSocket: keeps the subscription in line with what is watched."""

    def __init__(self, owner: HomeAssistant, socket: WebSocket) -> None:
        self.owner = owner
        self.socket = socket
        self.next_id = 1
        self.subscription: int | None = None
        self.pending_pong: int | None = None
        self.pong = asyncio.Event()

    def _id(self) -> int:
        self.next_id += 1
        return self.next_id

    async def run(self) -> None:
        reader = asyncio.create_task(self._read(), name="pixelhub-ha-read")
        try:
            while True:
                if reader.done():
                    reader.result()
                if self.owner._dirty.is_set():
                    self.owner._dirty.clear()
                    await self._subscribe()
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(PING_S):
                        await self._wait_dirty_or(reader)
                    continue
                await self._ping(reader)
        finally:
            reader.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await reader

    async def _wait_dirty_or(self, reader: asyncio.Task[None]) -> None:
        dirty = asyncio.ensure_future(self.owner._dirty.wait())
        try:
            await asyncio.wait({dirty, reader}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            dirty.cancel()

    async def _ping(self, reader: asyncio.Task[None]) -> None:
        self.pong.clear()
        self.pending_pong = self._id()
        await self.socket.send({"id": self.pending_pong, "type": "ping"})
        try:
            async with asyncio.timeout(PONG_TIMEOUT):
                pong = asyncio.ensure_future(self.pong.wait())
                try:
                    await asyncio.wait({pong, reader}, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    pong.cancel()
        except TimeoutError:
            raise ConnectionError("Home Assistant stopped answering pings") from None
        if reader.done():
            reader.result()
        now = self.owner._now()
        for entity_id, state in list(self.owner._states.items()):
            self.owner._publish(entity_id, state, now)  # alive: the values are current

    async def _subscribe(self) -> None:
        if self.subscription is not None:
            await self.socket.send(
                {"id": self._id(), "type": "unsubscribe_events", "subscription": self.subscription}
            )
            self.subscription = None
        entities: list[JsonValue] = [*sorted(self.owner._watchers)]
        if not entities:
            return
        self.subscription = self._id()
        await self.socket.send(
            {"id": self.subscription, "type": "subscribe_entities", "entity_ids": entities}
        )

    async def _read(self) -> None:
        while True:
            message = await self.socket.recv()
            if isinstance(message, dict):
                self._handle(message)

    def _handle(self, message: dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "pong" and message.get("id") == self.pending_pong:
            self.pong.set()
        elif kind == "result" and not message.get("success", True):
            raw_error = message.get("error")
            error: dict[str, Any] = raw_error if isinstance(raw_error, dict) else {}
            if message.get("id") == self.subscription:
                raise ConnectionError(f"subscribe failed: {error.get('message', 'unknown error')}")
        elif kind == "event" and message.get("id") == self.subscription:
            event = message.get("event")
            if isinstance(event, dict):
                self._apply(event)

    def _apply(self, event: dict[str, Any]) -> None:
        now = self.owner._now()
        states = self.owner._states
        added = event.get("a")
        if isinstance(added, dict):
            for entity_id, compressed in added.items():
                if isinstance(compressed, dict) and entity_id in self.owner._watchers:
                    self.owner._publish(entity_id, full_state(compressed), now)
        changes = event.get("c")
        if isinstance(changes, dict):
            for entity_id, diff in changes.items():
                current = states.get(entity_id)
                if current is None or not isinstance(diff, dict):
                    continue
                self.owner._publish(entity_id, _merge(current, diff), now)
        removed = event.get("r")
        if isinstance(removed, list):
            for entity_id in removed:
                if isinstance(entity_id, str):
                    states.pop(entity_id, None)


def _merge(current: dict[str, JsonValue], diff: dict[str, Any]) -> dict[str, JsonValue]:
    attributes = dict(current["attributes"]) if isinstance(current["attributes"], dict) else {}
    state = current["state"]
    last_changed = current["last_changed"]
    plus = diff.get("+")
    if isinstance(plus, dict):
        if "s" in plus:
            state = str(plus["s"])
        if isinstance(plus.get("a"), dict):
            attributes.update(plus["a"])
        if isinstance(plus.get("lc"), int | float):
            last_changed = datetime.fromtimestamp(plus["lc"], UTC).isoformat()
    minus = diff.get("-")
    if isinstance(minus, dict) and isinstance(minus.get("a"), list):
        for name in minus["a"]:
            attributes.pop(str(name), None)
    return {"state": state, "attributes": attributes, "last_changed": last_changed}


class HaEntity(PushProvider["JsonValue"]):
    """One entity's state: ``{"state", "attributes", "last_changed"}``."""

    id = HOME_ASSISTANT
    source = "home-assistant"
    refresh_interval = timedelta(seconds=10)
    stale_after = timedelta(seconds=3 * PING_S + PONG_TIMEOUT)
    """Pongs re-stamp values every 30 s, so this only trips once the link is gone."""

    def __init__(self, service: HomeAssistant, entity_id: str) -> None:
        self.service = service
        self.entity_id = entity_id

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.entity_id,)

    async def listen(self, sink: PushSink[JsonValue]) -> None:
        remove = self.service.watch(self.entity_id, sink.value)
        try:
            while True:
                if self.service.connected:
                    sink.ok()
                else:
                    sink.fail(self.service.status().last_error or "not connected to Home Assistant")
                await self.service.changed()
        finally:
            remove()

    def simulated(self) -> SimulatedEntity:
        return SimulatedEntity(self.entity_id)
