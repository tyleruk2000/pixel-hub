"""``ProviderManager``: shared fetching, caching and freshness for all apps.

One entry per ``ProviderKey`` holds the latest snapshot and fetch status. An
entry polls only while it has subscribers; unsubscribed entries keep their last
snapshot (so a quickly re-shown app does not refetch) until evicted to respect
``max_entries``.
"""

from __future__ import annotations

import asyncio
import email.utils
import logging
import random
from collections import OrderedDict
from collections.abc import Callable, Collection, Mapping
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Generic, Protocol, TypeVar

import httpx
import pydantic
from pydantic import BaseModel, ConfigDict

from pixelhub.providers.netguard import USER_AGENT
from pixelhub.providers.push import PushProvider
from pixelhub.providers.snapshot import SIMULATED, Snapshot

if TYPE_CHECKING:
    from collections.abc import Coroutine
    from types import TracebackType

    from pixelhub.providers.base import Provider, ProviderKey, SimulatedSource

log = logging.getLogger(__name__)

T = TypeVar("T")

DEFAULT_MAX_ENTRIES = 64
RETRY_AFTER_MAX = timedelta(hours=1)
"""Longest ``Retry-After`` honoured; longer values are clamped."""
HTTP_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
"""Socket-level backstop only; each provider's ``timeout`` bounds the whole fetch."""
HTTP_LIMITS = httpx.Limits(max_connections=8, max_keepalive_connections=4, keepalive_expiry=30.0)
_MAX_ERROR_LENGTH = 200


class Clock(Protocol):
    """Same shape as ``pixelhub.clock.Clock``; the engine's clock can be passed in."""

    def now(self) -> datetime: ...

    async def sleep_until(self, deadline: datetime) -> None: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep_until(self, deadline: datetime) -> None:
        while (remaining := (deadline - self.now()).total_seconds()) > 0:  # noqa: ASYNC110
            await asyncio.sleep(remaining)


class ProviderClosedError(RuntimeError):
    """The manager has been closed."""


class FetchTimeoutError(Exception):
    """A fetch took longer than the provider's ``timeout``."""


class ProviderState(StrEnum):
    IDLE = "idle"
    """No subscribers: not polling (a cached snapshot may remain)."""
    PENDING = "pending"
    """Subscribed, no data yet and no failure yet."""
    OK = "ok"
    """Last attempt succeeded and the snapshot is fresh."""
    STALE = "stale"
    """Last attempt succeeded but the snapshot is older than ``stale_after``."""
    ERROR = "error"
    """Last attempt failed; the last-known-good snapshot (if any) is still served."""


class ProviderStatus(BaseModel):
    """Health of one provider key, for the API and UI. JSON-serialisable."""

    model_config = ConfigDict(frozen=True)

    key: str
    provider_id: str
    state: ProviderState
    source: str
    """``"simulated"`` or the provider's live ``source`` label."""
    subscribers: int
    stale: bool
    """True if a snapshot exists and is past ``stale_after``."""
    last_success: datetime | None
    last_attempt: datetime | None
    last_error: str | None
    consecutive_failures: int
    next_attempt: datetime | None
    """None while idle."""


def backoff_delay(failures: int, base: timedelta, cap: timedelta, jitter: float) -> timedelta:
    """Delay before retry number ``failures`` (1-based): ``base * 2**(n-1)``, capped.

    ``jitter`` in [0, 1) scales the delay to between 50% and 100% ("equal jitter"),
    so many devices failing together do not retry in lockstep.
    """
    exponent = min(failures - 1, 30)
    delay = min(base * (1 << exponent), cap)
    return delay * (0.5 + 0.5 * jitter)


def parse_retry_after(value: str, now: datetime) -> timedelta | None:
    """``Retry-After`` as delta-seconds or an HTTP-date; None if unparseable."""
    value = value.strip()
    if value.isdigit():
        return timedelta(seconds=int(value))
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(when - now, timedelta(0))


def _retry_after(exc: Exception, now: datetime) -> timedelta | None:
    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (429, 503):
        header = exc.response.headers.get("retry-after")
        if header is not None and (delay := parse_retry_after(header, now)) is not None:
            return min(delay, RETRY_AFTER_MAX)
    return None


def describe_error(exc: Exception) -> str:
    """A short message for status/UI; never includes request URLs (they may hold keys)."""
    if isinstance(exc, httpx.HTTPStatusError):
        response = exc.response
        text = f"HTTP {response.status_code} {response.reason_phrase}".rstrip()
    elif isinstance(exc, pydantic.ValidationError):
        first = exc.errors(include_url=False, include_input=False)[0]
        location = ".".join(str(part) for part in first["loc"]) or "payload"
        text = f"invalid payload: {exc.error_count()} error(s), first at {location}: {first['msg']}"
    elif isinstance(exc, httpx.TimeoutException):
        text = f"request timed out ({type(exc).__name__})"
    elif isinstance(exc, FetchTimeoutError):
        text = str(exc)
    else:
        text = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
    return text[:_MAX_ERROR_LENGTH]


class _Entry:
    __slots__ = (
        "credentials",
        "failures",
        "in_flight",
        "key",
        "last_attempt",
        "last_error",
        "next_attempt",
        "provider",
        "simulation",
        "snapshot",
        "subscribers",
        "task",
    )

    def __init__(self, provider: Provider[Any], simulation: SimulatedSource[Any] | None) -> None:
        self.credentials: set[str] = set()
        self.key = provider.key
        self.provider = provider
        self.simulation = simulation
        self.subscribers: list[Subscription[Any]] = []
        self.snapshot: Snapshot[Any] | None = None
        self.failures = 0
        self.last_error: str | None = None
        self.last_attempt: datetime | None = None
        self.next_attempt: datetime | None = None
        """When polling (re)starts, the first attempt waits until this time."""
        self.task: asyncio.Task[None] | None = None
        self.in_flight = False
        """An attempt is running; unsubscribing lets it finish (bounded by the timeout)."""


class Subscription(Generic[T]):
    """An app's handle on one provider key. Close it when the app stops."""

    def __init__(
        self,
        manager: ProviderManager,
        entry: _Entry,
        on_change: Callable[[Snapshot[T]], None] | None,
    ) -> None:
        self._manager = manager
        self._entry = entry
        self._on_change = on_change
        self.closed = False

    @property
    def key(self) -> ProviderKey:
        return self._entry.key

    @property
    def snapshot(self) -> Snapshot[T] | None:
        """The latest snapshot, or None if no data has ever been obtained."""
        snapshot: Snapshot[T] | None = self._entry.snapshot
        return snapshot

    def status(self) -> ProviderStatus:
        return self._manager._status(self._entry)

    def close(self) -> None:
        """Unsubscribe (idempotent). Polling stops when the last subscriber closes."""
        if not self.closed:
            self.closed = True
            self._manager._unsubscribe(self._entry, self)

    def __enter__(self) -> Subscription[T]:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def _notify(self, snapshot: Snapshot[T]) -> None:
        if self._on_change is None or self.closed:
            return
        try:
            self._on_change(snapshot)
        except Exception:
            log.exception("on_change callback for %s failed", self.key)


class _Sink:
    """The ``PushSink`` one ``listen`` call writes to; inert once that call ended."""

    __slots__ = ("active", "entry", "manager")

    def __init__(self, manager: ProviderManager, entry: _Entry) -> None:
        self.manager = manager
        self.entry = entry
        self.active = True

    def value(self, value: object, at: datetime | None = None) -> None:
        if self.active:
            self.manager._record_success(self.entry, value, at, pushed=True)

    def ok(self) -> None:
        if self.active:
            self.entry.failures = 0
            self.entry.last_error = None
            self.entry.next_attempt = None

    def fail(self, error: str) -> None:
        if self.active:
            self.entry.failures = max(self.entry.failures, 1)
            self.entry.last_error = error[:200]
            self.entry.next_attempt = None


class ProviderManager:
    """Owns every provider's polling, the shared HTTP client and the snapshot cache.

    Construct one per process, ``start()`` it inside the running event loop and
    ``await aclose()`` on shutdown (or use ``async with``). ``subscribe`` may be
    called before ``start``; polling begins once started.

    ``simulate`` is ``True`` for global simulation mode, or a collection of
    provider ids to simulate individually; ``set_simulation`` changes it while
    running. ``clock``, ``transport`` and ``rng`` exist so tests run with virtual
    time, ``httpx.MockTransport`` and fixed jitter.
    """

    def __init__(
        self,
        *,
        clock: Clock | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        simulate: bool | Collection[str] = False,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        user_agent: str = USER_AGENT,
        rng: Callable[[], float] = random.random,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self._clock: Clock = clock or SystemClock()
        self._transport = transport
        self._simulate_default = simulate is True
        self._simulate_overrides: dict[str, bool] = (
            {} if isinstance(simulate, bool) else dict.fromkeys(simulate, True)
        )
        self._max_entries = max_entries
        self._user_agent = user_agent
        self._rng = rng
        self._entries: OrderedDict[ProviderKey, _Entry] = OrderedDict()
        self._tasks: set[asyncio.Task[None]] = set()
        self._next_slot: dict[str, datetime] = {}
        self._http: httpx.AsyncClient | None = None
        self._running = False
        self._closed = False

    # -- lifecycle ---------------------------------------------------------------

    def start(self) -> None:
        """Begin polling subscribed entries. Call from inside the running event loop."""
        if self._closed:
            raise ProviderClosedError("provider manager is closed")
        self._running = True
        for entry in self._entries.values():
            if entry.subscribers:
                self._ensure_polling(entry)

    async def aclose(self) -> None:
        """Stop all polling, wait for every task to finish, close the HTTP client."""
        self._running = False
        self._closed = True
        tasks = set(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks)
        for entry in self._entries.values():
            entry.task = None
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    async def __aenter__(self) -> ProviderManager:
        self.start()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    # -- public API --------------------------------------------------------------

    def is_simulated(self, provider_id: str) -> bool:
        return self._simulate_overrides.get(provider_id, self._simulate_default)

    def set_simulation(self, default: bool, overrides: Mapping[str, bool] | None = None) -> bool:  # noqa: FBT001
        """Switch simulation mode at runtime: ``default`` for every provider id,
        ``overrides`` (id -> simulated?) for individual ones.

        Entries whose mode changes drop their cached snapshot and fetch status (live
        and simulated data are never mixed) and, if subscribed, attempt again at once.
        Subscribers are not called until the new data arrives, so callers that show
        data should re-render after this. Returns True if any entry changed mode.
        """
        self._simulate_default = default
        self._simulate_overrides = dict(overrides or {})
        changed = False
        for entry in self._entries.values():
            simulated = self.is_simulated(entry.provider.id)
            if simulated == (entry.simulation is not None):
                continue
            changed = True
            entry.simulation = entry.provider.simulated() if simulated else None
            entry.snapshot = None
            entry.failures = 0
            entry.last_error = None
            entry.last_attempt = None
            entry.next_attempt = None
            if entry.task is not None:
                entry.task.cancel()  # aclose() still awaits it via self._tasks
                entry.task = None
            if self._running and entry.subscribers:
                self._ensure_polling(entry)
            log.info("provider %s now %s", entry.key, "simulated" if simulated else "live")
        return changed

    async def wait_for_data(self, timeout: float) -> None:  # noqa: ASYNC109 - real-time bound
        """Wait (in real time) until every subscribed entry has data or has failed once.

        For one-shot renders (``pixelhub render``); the service never needs it.
        """
        async with asyncio.timeout(timeout):
            while any(  # noqa: ASYNC110 - CLI only; polling is simpler than an event here
                e.subscribers and e.snapshot is None and not e.failures
                for e in self._entries.values()
            ):
                await asyncio.sleep(0.02)

    def credential_changed(self, name: str) -> None:
        """Retire affected providers before the hub restarts their app subscribers.

        A cache key is public and deliberately excludes credentials. Neither a
        successful private snapshot nor a failed attempt's backoff should move to
        the replacement provider. The old task can only write to the retired entry.
        """
        for key, entry in list(self._entries.items()):
            if name in entry.credentials:
                del self._entries[key]
                entry.snapshot = None
                if entry.task is not None:
                    entry.task.cancel()
                    entry.task = None

    def subscribe(
        self,
        provider: Provider[T],
        on_change: Callable[[Snapshot[T]], None] | None = None,
        *,
        credentials: Collection[str] = (),
    ) -> Subscription[T]:
        """Share ``provider``'s data; ``on_change`` runs (synchronously) on new data.

        "New" means the first snapshot, a different value, or fresh data after the
        previous snapshot had gone stale. A typical callback is ``request_render``.
        """
        if self._closed:
            raise ProviderClosedError("provider manager is closed")
        key = provider.key
        entry = self._entries.get(key)
        if entry is None:
            provider.validate_settings()
            simulation = provider.simulated() if self.is_simulated(provider.id) else None
            entry = _Entry(provider, simulation)
            self._entries[key] = entry
        elif type(entry.provider) is not type(provider):
            raise ValueError(
                f"provider key {key} is already used by {type(entry.provider).__name__}"
            )
        self._entries.move_to_end(key)
        entry.credentials.update(credentials)
        subscription = Subscription(self, entry, on_change)
        entry.subscribers.append(subscription)
        self._evict()  # after subscribing, so the new entry is never the one dropped
        if self._running:
            self._ensure_polling(entry)
        return subscription

    def snapshot(self, key: ProviderKey) -> Snapshot[Any] | None:
        entry = self._entries.get(key)
        return entry.snapshot if entry is not None else None

    def status(self, key: ProviderKey) -> ProviderStatus | None:
        entry = self._entries.get(key)
        return self._status(entry) if entry is not None else None

    def statuses(self) -> list[ProviderStatus]:
        """Status of every cached key, subscribed or not."""
        return [self._status(entry) for entry in self._entries.values()]

    # -- internals ---------------------------------------------------------------

    def _status(self, entry: _Entry) -> ProviderStatus:
        now = self._clock.now()
        snapshot = entry.snapshot
        stale = snapshot is not None and snapshot.is_stale(now)
        if not entry.subscribers:
            state = ProviderState.IDLE
        elif entry.failures:
            state = ProviderState.ERROR
        elif snapshot is None:
            state = ProviderState.PENDING
        else:
            state = ProviderState.STALE if stale else ProviderState.OK
        return ProviderStatus(
            key=str(entry.key),
            provider_id=entry.provider.id,
            state=state,
            source=SIMULATED if entry.simulation is not None else entry.provider.source,
            subscribers=len(entry.subscribers),
            stale=stale,
            last_success=snapshot.fetched_at if snapshot is not None else None,
            last_attempt=entry.last_attempt,
            last_error=entry.last_error,
            consecutive_failures=entry.failures,
            next_attempt=entry.next_attempt if entry.subscribers else None,
        )

    def _unsubscribe(self, entry: _Entry, subscription: Subscription[Any]) -> None:
        entry.subscribers.remove(subscription)
        if self._entries.get(entry.key) is entry:
            self._entries.move_to_end(entry.key)
        if not entry.subscribers and entry.task is not None and not entry.in_flight:
            entry.task.cancel()  # aclose() still awaits it via self._tasks
            entry.task = None
            log.debug("provider %s idle", entry.key)
        # While a fetch is in flight the task finishes it, caches the result (so a quick
        # preview still fills the cache) and then stops itself in _poll.

    def _evict(self) -> None:
        """Drop least-recently-used unsubscribed entries beyond ``max_entries``."""
        excess = len(self._entries) - self._max_entries
        if excess <= 0:
            return
        idle = [key for key, entry in self._entries.items() if not entry.subscribers]
        for key in idle[:excess]:
            del self._entries[key]
        if excess > len(idle):
            log.warning(
                "%d provider keys are subscribed, above max_entries=%d",
                len(self._entries),
                self._max_entries,
            )

    def _ensure_polling(self, entry: _Entry) -> None:
        if entry.task is None:
            entry.task = self._spawn(self._poll(entry), f"provider:{entry.key}")
            log.debug("provider %s polling", entry.key)

    def _spawn(self, coro: Coroutine[Any, Any, None], name: str) -> asyncio.Task[None]:
        task = asyncio.create_task(coro, name=name)
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and (exc := task.exception()) is not None:
            log.error("provider task %s crashed", task.get_name(), exc_info=exc)

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:  # created lazily: pure simulation never builds an SSL context
            self._http = httpx.AsyncClient(
                transport=self._transport,
                headers={"User-Agent": self._user_agent},
                timeout=HTTP_TIMEOUT,
                limits=HTTP_LIMITS,
            )
        return self._http

    async def _poll(self, entry: _Entry) -> None:
        if entry.simulation is None and isinstance(entry.provider, PushProvider):
            await self._listen(entry, entry.provider)
            return
        while True:
            if entry.next_attempt is not None and entry.next_attempt > self._clock.now():
                await self._clock.sleep_until(entry.next_attempt)
            entry.in_flight = True
            try:
                await self._attempt(entry)
            finally:
                entry.in_flight = False
            if not entry.subscribers:
                entry.task = None
                log.debug("provider %s idle", entry.key)
                return

    async def _listen(self, entry: _Entry, provider: PushProvider[Any]) -> None:
        """Run a push provider's ``listen`` until cancelled, retrying with backoff."""
        while True:
            if entry.failures and entry.next_attempt is not None:
                await self._clock.sleep_until(entry.next_attempt)
            entry.last_attempt = self._clock.now()
            sink = _Sink(self, entry)
            try:
                await provider.listen(sink)
                raise ConnectionError("the source stopped sending")  # noqa: TRY301
            except Exception as exc:  # noqa: BLE001 - recorded like a failed fetch
                self._record_failure(entry, exc)
            finally:
                sink.active = False

    async def _attempt(self, entry: _Entry) -> None:
        provider = entry.provider
        try:
            if entry.simulation is not None:
                entry.last_attempt = self._clock.now()
                value = entry.simulation.sample(entry.last_attempt)
            else:
                await self._rate_limit(provider)
                entry.last_attempt = self._clock.now()
                value = await self._fetch(provider)
        except Exception as exc:  # noqa: BLE001 - any fetch failure is recorded, not raised
            self._record_failure(entry, exc)
        else:
            self._record_success(entry, value)

    async def _rate_limit(self, provider: Provider[Any]) -> None:
        interval = provider.min_request_interval
        if interval is None:
            return
        now = self._clock.now()
        slot = max(now, self._next_slot.get(provider.id, now))
        self._next_slot[provider.id] = slot + interval  # reserve before awaiting
        if slot > now:
            await self._clock.sleep_until(slot)

    async def _fetch(self, provider: Provider[T]) -> T:
        """Run ``provider.fetch`` against a timer on the injected clock."""
        deadline = self._clock.now() + provider.timeout
        fetch = asyncio.ensure_future(provider.fetch(self._client()))
        timer = asyncio.ensure_future(self._clock.sleep_until(deadline))
        try:
            await asyncio.wait({fetch, timer}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            fetch.cancel()
            timer.cancel()
            await asyncio.wait({fetch, timer})
        if fetch.cancelled():
            raise FetchTimeoutError(
                f"timed out after {provider.timeout.total_seconds():g}s"
            ) from None
        return fetch.result()

    def _record_success(
        self,
        entry: _Entry,
        value: Any,  # noqa: ANN401
        at: datetime | None = None,
        *,
        pushed: bool = False,
    ) -> None:
        now = self._clock.now()
        provider = entry.provider
        previous = entry.snapshot
        source = SIMULATED if entry.simulation is not None else provider.source
        snapshot = Snapshot(value, min(at, now) if at else now, source, provider.stale_after)
        entry.snapshot = snapshot
        entry.failures = 0
        entry.last_error = None
        entry.next_attempt = None if pushed else now + provider.refresh_interval
        changed = (
            previous is None
            or previous.value != value
            or previous.source != source
            or previous.is_stale(now)
        )
        if changed:
            for subscription in tuple(entry.subscribers):
                subscription._notify(snapshot)

    def _record_failure(self, entry: _Entry, exc: Exception) -> None:
        now = self._clock.now()
        provider = entry.provider
        entry.failures += 1
        entry.last_error = describe_error(exc)
        delay = backoff_delay(
            entry.failures, provider.backoff_base, provider.backoff_max, self._rng()
        )
        retry_after = _retry_after(exc, now)
        if retry_after is not None:
            delay = max(delay, retry_after)
        entry.next_attempt = now + delay
        log.warning(
            "provider %s failed (%d in a row): %s; retrying in %.0fs",
            entry.key,
            entry.failures,
            entry.last_error,
            delay.total_seconds(),
        )
