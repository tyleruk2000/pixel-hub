"""The MQTT client connection: one per process, shared by every app and the state bridge.

``paho-mqtt`` (2.x) does the protocol; its network loop runs in its own thread
(``loop_start``) so this works on every asyncio event loop, including the
Windows proactor loop, which has no ``add_reader``. Everything paho reports is
handed to the event loop with ``call_soon_threadsafe``; incoming messages go
through a bounded inbox that is drained in batches, so a flood costs a fixed
amount of memory and one loop callback per batch.

Reconnecting is ours, not paho's: after a lost or failed connection the
supervisor waits ``min(1 s * 2**(n-1), 60 s)`` with equal jitter (the provider
manager's ``backoff_delay``) and connects again, re-subscribing every filter in
use. Subscriptions are reference counted: a filter is subscribed at the broker
while at least one watcher holds it.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import logging
import random
import ssl
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict

from pixelhub.integrations.mqtt import client_available
from pixelhub.integrations.mqtt.topics import MAX_PAYLOAD, LatestCache, Message, decode, matches
from pixelhub.providers.manager import backoff_delay

if TYPE_CHECKING:
    from collections.abc import Awaitable

    import paho.mqtt.client as paho

log = logging.getLogger(__name__)

INBOX_LIMIT = 2048
"""Messages waiting for the event loop; beyond this the oldest are dropped (and counted)."""
CONNECT_TIMEOUT = 10.0
BACKOFF_BASE = timedelta(seconds=1)
BACKOFF_MAX = timedelta(seconds=60)
RATE_WINDOW = 10
"""Seconds over which messages per second are averaged."""
MAX_OUTGOING_QUEUE = 100

MessageCallback = Callable[[Message], None]


class LinkState(StrEnum):
    DISABLED = "disabled"
    UNAVAILABLE = "unavailable"
    """paho-mqtt is not installed."""
    CONNECTING = "connecting"
    CONNECTED = "connected"
    ERROR = "error"
    """The last attempt failed; retrying after a backoff."""


class MqttStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: LinkState
    broker: str | None
    last_error: str | None
    connected_since: datetime | None
    next_retry_at: datetime | None
    failures: int
    messages_received: int
    messages_per_s: float
    dropped: int
    """Oversize payloads and inbox overflow."""
    topics_cached: int
    subscriptions: int


@dataclass(frozen=True, slots=True)
class Endpoint:
    """Everything needed to connect; built from ``MqttSettings`` plus the password."""

    host: str
    port: int
    client_id: str
    username: str = ""
    password: str | None = field(default=None, repr=False)
    tls: bool = False
    tls_insecure: bool = False
    ca_certificate: str = field(default="", repr=False)
    keepalive_s: int = 60
    will: tuple[str, bytes] | None = None
    """Last will: (topic, payload), published retained by the broker if we vanish."""

    @property
    def address(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{host}:{self.port}"


class _Watcher:
    __slots__ = ("callback", "closed", "topic_filter")

    def __init__(self, topic_filter: str, callback: MessageCallback) -> None:
        self.topic_filter = topic_filter
        self.callback = callback
        self.closed = False


class Watch:
    """A watcher's handle: ``close()`` releases its share of the subscription."""

    def __init__(self, client: MqttClient, watcher: _Watcher) -> None:
        self._client = client
        self._watcher = watcher

    def close(self) -> None:
        if not self._watcher.closed:
            self._watcher.closed = True
            self._client._unwatch(self._watcher)

    def __enter__(self) -> Watch:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def tls_context(endpoint: Endpoint) -> ssl.SSLContext:
    context = ssl.create_default_context(cadata=endpoint.ca_certificate or None)
    if endpoint.tls_insecure:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


def new_paho(endpoint: Endpoint) -> paho.Client:
    import paho.mqtt.client as mqtt  # noqa: PLC0415 - optional dependency, imported lazily
    from paho.mqtt.enums import CallbackAPIVersion  # noqa: PLC0415

    client = mqtt.Client(
        CallbackAPIVersion.VERSION2,
        client_id=endpoint.client_id,
        protocol=mqtt.MQTTv311,
        reconnect_on_failure=False,
    )
    if endpoint.username:
        client.username_pw_set(endpoint.username, endpoint.password or None)
    if endpoint.tls:
        client.tls_set_context(tls_context(endpoint))
    if endpoint.will is not None:
        topic, payload = endpoint.will
        client.will_set(topic, payload, qos=1, retain=True)
    client.max_queued_messages_set(MAX_OUTGOING_QUEUE)
    return client


def describe(exc: BaseException) -> str:
    if isinstance(exc, ssl.SSLCertVerificationError):
        return f"certificate not trusted: {exc.verify_message}"
    if isinstance(exc, ConnectionRefusedError):
        return "connection refused (is the broker running on that port?)"
    if isinstance(exc, TimeoutError):
        return "no answer from the broker (timed out)"
    if isinstance(exc, OSError) and exc.strerror:
        return exc.strerror
    text = str(exc)
    return text[:200] if text else type(exc).__name__


class BrokerRefusedError(ConnectionError):
    """The broker answered CONNECT with a failure (bad credentials, not authorised...)."""


class MqttClient:
    """The process-wide connection. ``configure`` (re)connects or stops it."""

    def __init__(
        self,
        *,
        now: Callable[[], datetime],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: Callable[[], float] = random.random,
        factory: Callable[[Endpoint], paho.Client] = new_paho,
    ) -> None:
        self._now = now
        self._sleep = sleep
        self._rng = rng
        self._factory = factory
        self._endpoint: Endpoint | None = None
        self._task: asyncio.Task[None] | None = None
        self._paho: paho.Client | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._state = LinkState.DISABLED
        self._last_error: str | None = None
        self._connected_since: datetime | None = None
        self._next_retry: datetime | None = None
        self._failures = 0
        self._filters: dict[str, list[_Watcher]] = {}
        self._cache = LatestCache()
        self._inbox: deque[tuple[str, bytes, bool]] = deque()
        self._inbox_lock = threading.Lock()
        self._drain_scheduled = False
        self._received = 0
        self._dropped = 0
        self._rate: deque[tuple[int, int]] = deque(maxlen=RATE_WINDOW + 1)
        self._changed = asyncio.Event()
        self.on_connected: list[Callable[[], None]] = []
        """Called on the event loop after every successful (re)connect."""

    # -- lifecycle -----------------------------------------------------------------------

    @property
    def endpoint(self) -> Endpoint | None:
        return self._endpoint

    @property
    def connected(self) -> bool:
        return self._state is LinkState.CONNECTED

    async def configure(self, endpoint: Endpoint | None) -> None:
        """Connect to ``endpoint`` (reconnecting if it changed), or stop with None."""
        if endpoint == self._endpoint and (endpoint is None or self._task is not None):
            return
        await self.stop()
        self._endpoint = endpoint
        if endpoint is None:
            return
        if not client_available():
            self._set_state(LinkState.UNAVAILABLE, "paho-mqtt is not installed")
            return
        self._loop = asyncio.get_running_loop()
        self._failures = 0
        self._task = asyncio.create_task(self._supervise(endpoint), name="pixelhub-mqtt")

    async def stop(self, *, final: tuple[str, bytes] | None = None) -> None:
        """Disconnect cleanly; ``final`` is published (retained) first, e.g. "offline"."""
        task, self._task = self._task, None
        client = self._paho
        if client is not None and final is not None and self.connected:
            topic, payload = final
            with contextlib.suppress(Exception):
                info = client.publish(topic, payload, qos=1, retain=True)
                await asyncio.to_thread(info.wait_for_publish, 2.0)
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._endpoint = None
        self._cache.clear()
        self._set_state(LinkState.DISABLED, None)

    # -- watching and publishing ---------------------------------------------------------

    def watch(self, topic_filter: str, callback: MessageCallback, *, replay: bool = True) -> Watch:
        """Call ``callback`` for every message matching ``topic_filter``. With ``replay``
        the cached latest message of an exact topic is delivered at once."""
        watcher = _Watcher(topic_filter, callback)
        watchers = self._filters.setdefault(topic_filter, [])
        watchers.append(watcher)
        if len(watchers) == 1 and self._paho is not None and self.connected:
            self._paho.subscribe(topic_filter, qos=0)
        if replay and (cached := self._cache.get(topic_filter)) is not None:
            callback(cached)
        return Watch(self, watcher)

    def _unwatch(self, watcher: _Watcher) -> None:
        watchers = self._filters.get(watcher.topic_filter, [])
        if watcher in watchers:
            watchers.remove(watcher)
        if not watchers and watcher.topic_filter in self._filters:
            del self._filters[watcher.topic_filter]
            if self._paho is not None and self.connected:
                self._paho.unsubscribe(watcher.topic_filter)

    def publish(
        self, topic: str, payload: bytes | str, *, retain: bool = False, qos: int = 0
    ) -> bool:
        """Queue a message; False if not connected (nothing is buffered across outages)."""
        if self._paho is None or not self.connected:
            return False
        info = self._paho.publish(topic, payload, qos=qos, retain=retain)
        return info.rc == 0

    def recent(self, topic_filter: str, limit: int = 50) -> list[Message]:
        """Cached latest messages of topics matching ``topic_filter``, newest first."""
        return self._cache.matching(topic_filter, limit)

    async def changed(self) -> None:
        """Wait until the link state changes."""
        await self._changed.wait()

    # -- status --------------------------------------------------------------------------

    def status(self) -> MqttStatus:
        return MqttStatus(
            state=self._state,
            broker=self._endpoint.address if self._endpoint else None,
            last_error=self._last_error,
            connected_since=self._connected_since,
            next_retry_at=self._next_retry if self._state is LinkState.ERROR else None,
            failures=self._failures,
            messages_received=self._received,
            messages_per_s=self._messages_per_s(),
            dropped=self._dropped,
            topics_cached=len(self._cache),
            subscriptions=len(self._filters),
        )

    def _messages_per_s(self) -> float:
        now = int(time.monotonic())
        total = sum(count for second, count in self._rate if now - RATE_WINDOW <= second < now)
        return round(total / RATE_WINDOW, 1)

    def _set_state(self, state: LinkState, error: str | None) -> None:
        self._state = state
        self._last_error = error
        self._connected_since = self._now() if state is LinkState.CONNECTED else None
        self._changed.set()
        self._changed = asyncio.Event()

    # -- connection supervisor -----------------------------------------------------------

    async def _supervise(self, endpoint: Endpoint) -> None:
        while True:
            self._set_state(LinkState.CONNECTING, self._last_error)
            try:
                await self._session(endpoint)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - every failure is reported and retried
                self._failures += 1
                message = describe(exc)
                delay = backoff_delay(self._failures, BACKOFF_BASE, BACKOFF_MAX, self._rng())
                self._next_retry = self._now() + delay
                self._set_state(LinkState.ERROR, message)
                log.warning(
                    "MQTT %s: %s; retrying in %.0fs",
                    endpoint.address,
                    message,
                    delay.total_seconds(),
                )
                await self._sleep(delay.total_seconds())

    async def _session(self, endpoint: Endpoint) -> None:
        loop = asyncio.get_running_loop()
        connack: asyncio.Future[str | None] = loop.create_future()
        lost: asyncio.Future[str] = loop.create_future()
        client = self._factory(endpoint)

        def settle(future: asyncio.Future[Any], value: object) -> None:
            if not future.done():
                future.set_result(value)

        def on_connect(_c: object, _u: object, _f: object, reason: Any, _p: object) -> None:  # noqa: ANN401
            failed = getattr(reason, "is_failure", False)
            loop.call_soon_threadsafe(settle, connack, str(reason) if failed else None)

        def on_disconnect(_c: object, _u: object, _f: object, reason: Any, _p: object) -> None:  # noqa: ANN401
            text = str(reason) if reason is not None else "disconnected"
            loop.call_soon_threadsafe(settle, lost, f"connection lost ({text})")

        def on_message(_c: object, _u: object, message: Any) -> None:  # noqa: ANN401
            self._enqueue(message.topic, message.payload, bool(message.retain))

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        try:
            await asyncio.wait_for(
                asyncio.to_thread(
                    client.connect, endpoint.host, endpoint.port, endpoint.keepalive_s
                ),
                CONNECT_TIMEOUT,
            )
            client.loop_start()
            refused = await asyncio.wait_for(connack, CONNECT_TIMEOUT)
            if refused is not None:
                raise BrokerRefusedError(f"broker refused the connection: {refused}")
            self._paho = client
            self._failures = 0
            self._next_retry = None
            self._set_state(LinkState.CONNECTED, None)
            log.info("MQTT connected to %s", endpoint.address)
            for topic_filter in self._filters:
                client.subscribe(topic_filter, qos=0)
            for hook in list(self.on_connected):
                try:
                    hook()
                except Exception:
                    log.exception("MQTT on-connect hook failed")
            raise ConnectionError(await lost)
        finally:
            self._paho = None
            await asyncio.shield(asyncio.to_thread(_shutdown, client))

    def _enqueue(self, topic: str, payload: bytes, retained: bool) -> None:  # noqa: FBT001
        """In paho's thread: queue for the loop, scheduling at most one drain at a time."""
        with self._inbox_lock:
            if len(self._inbox) >= INBOX_LIMIT:
                self._inbox.popleft()
                self._dropped += 1
            self._inbox.append((topic, payload, retained))
            if self._drain_scheduled or self._loop is None:
                return
            self._drain_scheduled = True
        self._loop.call_soon_threadsafe(self._drain)

    def _drain(self) -> None:
        with self._inbox_lock:
            batch = list(self._inbox)
            self._inbox.clear()
            self._drain_scheduled = False
        now = self._now()
        second = int(time.monotonic())
        if self._rate and self._rate[-1][0] == second:
            self._rate[-1] = (second, self._rate[-1][1] + len(batch))
        else:
            self._rate.append((second, len(batch)))
        for topic, payload, retained in batch:
            self._received += 1
            if len(payload) > MAX_PAYLOAD:
                self._dropped += 1
                continue
            message = Message(topic, decode(payload), len(payload), retained, now, payload)
            self._cache.put(dataclasses.replace(message, payload=b""))
            self._dispatch(message)

    def _dispatch(self, message: Message) -> None:
        for topic_filter, watchers in list(self._filters.items()):
            if not matches(topic_filter, message.topic):
                continue
            for watcher in list(watchers):
                if watcher.closed:
                    continue
                try:
                    watcher.callback(message)
                except Exception:
                    log.exception("MQTT watcher for %s failed", topic_filter)


def _shutdown(client: paho.Client) -> None:
    """In a worker thread: paho's ``loop_stop`` joins its network thread."""
    with contextlib.suppress(Exception):
        client.disconnect()
    with contextlib.suppress(Exception):
        client.loop_stop()


@dataclass(frozen=True, slots=True)
class ProbeResult:
    ok: bool
    message: str
    elapsed_ms: int


async def probe(
    endpoint: Endpoint,
    *,
    timeout: float = 8.0,  # noqa: ASYNC109 - a plain deadline for one connection test
    factory: Callable[[Endpoint], paho.Client] = new_paho,
) -> ProbeResult:
    """Connect once with a separate client and report what happened (for "Test")."""
    if not client_available():
        return ProbeResult(ok=False, message="paho-mqtt is not installed", elapsed_ms=0)
    started = time.monotonic()
    loop = asyncio.get_running_loop()
    connack: asyncio.Future[str | None] = loop.create_future()
    client = factory(endpoint)

    def answer(refused: str | None) -> None:
        if not connack.done():
            connack.set_result(refused)

    def on_connect(_c: object, _u: object, _f: object, reason: Any, _p: object) -> None:  # noqa: ANN401
        failed = getattr(reason, "is_failure", False)
        loop.call_soon_threadsafe(answer, str(reason) if failed else None)

    client.on_connect = on_connect
    try:
        async with asyncio.timeout(timeout):
            await asyncio.to_thread(client.connect, endpoint.host, endpoint.port, 10)
            client.loop_start()
            refused = await connack
    except Exception as exc:  # noqa: BLE001 - reported to the owner
        message = (
            "no answer from the broker (timed out)"
            if isinstance(exc, TimeoutError)
            else describe(exc)
        )
        result = ProbeResult(ok=False, message=message, elapsed_ms=_ms(started))
    else:
        if refused is None:
            result = ProbeResult(
                ok=True, message=f"connected to {endpoint.address}", elapsed_ms=_ms(started)
            )
        else:
            result = ProbeResult(
                ok=False, message=f"broker refused: {refused}", elapsed_ms=_ms(started)
            )
    finally:
        await asyncio.to_thread(_shutdown, client)
    return result


def _ms(started: float) -> int:
    return round((time.monotonic() - started) * 1000)
