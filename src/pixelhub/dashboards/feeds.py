"""Live app state for dashboards: one shared feed per source, reference counted.

A feed keeps its app running in the background (``Engine.hold``, no rendering) while at
least one dashboard viewer needs it, reads ``state()`` when the app asks to be redrawn
and every ``poll_s`` otherwise, and publishes only when the redacted state or its
metadata changed, at most once per ``min_interval_s``. Subscribers keep only the newest
message per source (a slow tablet drops intermediate states instead of queueing them).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pixelhub.dashboards.model import SYSTEM_SOURCE
from pixelhub.engine.tasks import cancel_and_wait, spawn

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from datetime import datetime

    from pixelhub.engine import Engine
    from pixelhub.providers import ProviderStatus
    from pixelhub.registry import AppRegistry

log = logging.getLogger(__name__)

SECRET_KEY = re.compile(
    r"(pass(word|wd)?|secret|token|api[_-]?key|credential|authori[sz]ation|cookie|private[_-]?key)",
    re.IGNORECASE,
)
"""State keys never sent to a dashboard, at any depth, whoever is watching."""
MAX_STATE_BYTES = 256 * 1024
"""A larger state is replaced by an error (dashboards are not a bulk data API)."""
HOLD_RETRY_S = 30.0


def redact(value: Any) -> Any:  # noqa: ANN401 - JSON
    """Drop secret-looking keys anywhere in a JSON-able value."""
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items() if not SECRET_KEY.search(str(k))}
    if isinstance(value, list | tuple):
        return [redact(v) for v in value]
    return value


def _sensitive(plugin: object) -> frozenset[str]:
    """Top-level state keys an app marks personal (``sensitive_state``): hidden from
    anonymous viewers of public dashboards."""
    keys = getattr(plugin, "sensitive_state", ())
    if isinstance(keys, str):
        return frozenset({keys})
    try:
        return frozenset(str(k) for k in keys)
    except TypeError:
        return frozenset()


def data_meta(statuses: Iterable[ProviderStatus]) -> dict[str, Any]:
    """The combined freshness of an app's provider subscriptions."""
    items = list(statuses)
    if not items:
        return {"data": "none", "simulated": False, "fetched_at": None, "error": None}
    successes = [s.last_success for s in items if s.last_success is not None]
    if len(successes) < len(items):
        failed = any(s.consecutive_failures > 0 for s in items)
        data = "error" if failed else "waiting"
    elif any(s.stale for s in items):
        data = "stale"
    else:
        data = "ok"
    errors = [s.last_error for s in items if s.last_error and s.consecutive_failures > 0]
    return {
        "data": data,
        "simulated": any(s.source == "simulated" for s in items),
        "fetched_at": min(successes).isoformat() if successes else None,
        "error": errors[0] if errors else None,
    }


@dataclass(slots=True, eq=False)
class Subscriber:
    """One viewer: the sources it wants and the newest unsent message per source."""

    public: bool
    """Anonymous viewer of a public dashboard: no sensitive keys, no system source."""
    sources: frozenset[str] = frozenset()
    pending: dict[str, dict[str, Any]] = field(default_factory=dict)
    ready: asyncio.Event = field(default_factory=asyncio.Event)

    def offer(self, source: str, message: dict[str, Any], sensitive: frozenset[str]) -> None:
        if self.public and sensitive and isinstance(message.get("state"), dict):
            state = {k: v for k, v in message["state"].items() if k not in sensitive}
            message = {**message, "state": state}
        self.pending[source] = message
        self.ready.set()

    async def next(self) -> list[dict[str, Any]]:
        """Wait for and take every pending message."""
        await self.ready.wait()
        self.ready.clear()
        messages = list(self.pending.values())
        self.pending.clear()
        return messages


class Feed:
    """The state of one source, published to its subscribers on change."""

    def __init__(self, source: str, hub: FeedHub) -> None:
        self.source = source
        self._hub = hub
        self.subscribers: set[Subscriber] = set()
        self._woken = asyncio.Event()
        self._digest = ""
        self.revision = 0
        self.message: dict[str, Any] | None = None
        self._task: asyncio.Task[None] | None = None
        self._held = False

    def start(self) -> None:
        self._task = spawn(self._run(), name=f"pixelhub-dashfeed-{self.source}")

    async def stop(self) -> None:
        if self._task is not None:
            await cancel_and_wait(self._task)
            self._task = None
        await self._release()

    def wake(self) -> None:
        self._woken.set()

    async def _hold(self) -> None:
        if self._held or self.source == SYSTEM_SOURCE:
            return
        try:
            await self._hub.engine.hold(self.source, self.wake)
        except Exception as exc:  # noqa: BLE001 - recorded in the app's health; retried
            log.info("dashboard feed %s: app did not start: %s", self.source, exc)
            return
        self._held = True

    async def _release(self) -> None:
        if self._held:
            self._held = False
            await self._hub.engine.release(self.source, self.wake)

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        await self._hold()
        next_hold_try = loop.time() + HOLD_RETRY_S
        try:
            while True:
                self.publish()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._woken.wait(), self._hub.poll_s)
                self._woken.clear()
                await asyncio.sleep(self._hub.min_interval_s)
                if not self._held and self.source != SYSTEM_SOURCE and loop.time() > next_hold_try:
                    next_hold_try = loop.time() + HOLD_RETRY_S
                    await self._hold()
        finally:
            await self._release()

    def snapshot(self) -> dict[str, Any]:
        """The current state and metadata, redacted (no change detection)."""
        hub = self._hub
        meta: dict[str, Any]
        if self.source == SYSTEM_SOURCE:
            state: Any = hub.system()
            meta = {"health": "ok", "running": True, "message": None, **data_meta(())}
        else:
            app = hub.registry.apps.get(self.source)
            if app is None:
                return {"state": None, "meta": {"health": "failed", "message": "not installed"}}
            try:
                state = redact(app.plugin.state())
            except Exception as exc:
                log.exception("app %s raised in state()", self.source)
                state = None
                meta_error: str | None = f"state() failed: {exc!r}"
            else:
                meta_error = None
            health = hub.engine.health(self.source)
            meta = {
                "health": "failed" if meta_error else health.status.value,
                "message": meta_error or health.message,
                "running": hub.engine.is_running(self.source),
                **data_meta(hub.statuses(self.source)),
            }
        return {"state": state, "meta": meta}

    def publish(self, *, force: bool = False) -> None:
        body = self.snapshot()
        try:
            encoded = json.dumps(body, separators=(",", ":"), sort_keys=True, default=str)
        except (TypeError, ValueError) as exc:
            body = {"state": None, "meta": {"health": "failed", "message": f"not JSON: {exc}"}}
            encoded = json.dumps(body, sort_keys=True)
        if len(encoded) > MAX_STATE_BYTES:
            body = {"state": None, "meta": {"health": "failed", "message": "state too large"}}
            encoded = json.dumps(body, sort_keys=True)
        digest = hashlib.blake2b(encoded.encode(), digest_size=12).hexdigest()
        if digest == self._digest and not force:
            return
        self._digest = digest
        self.revision += 1
        body = json.loads(encoded)  # plain JSON types, so every viewer gets the same thing
        body["meta"]["updated_at"] = self._hub.now().isoformat()
        self.message = {"type": "state", "source": self.source, "rev": self.revision, **body}
        sensitive = self._hub.sensitive(self.source)
        for subscriber in self.subscribers:
            subscriber.offer(self.source, self.message, sensitive)


class FeedHub:
    """Feeds by source, started by the first subscriber and stopped after the last."""

    def __init__(
        self,
        *,
        engine: Engine,
        registry: AppRegistry,
        statuses: Callable[[str], list[ProviderStatus]],
        system: Callable[[], dict[str, Any]],
        now: Callable[[], datetime],
        min_interval_s: float = 1.0,
        poll_s: float = 2.0,
    ) -> None:
        self.engine = engine
        self.registry = registry
        self.statuses = statuses
        self.system = system
        self.now = now
        self.min_interval_s = min_interval_s
        self.poll_s = poll_s
        self._feeds: dict[str, Feed] = {}
        self._lock = asyncio.Lock()

    def sensitive(self, source: str) -> frozenset[str]:
        app = self.registry.apps.get(source)
        return _sensitive(app.plugin) if app is not None else frozenset()

    def active(self) -> dict[str, int]:
        """Source → number of subscribers (diagnostics, tests)."""
        return {source: len(feed.subscribers) for source, feed in self._feeds.items()}

    def _allowed(self, subscriber: Subscriber, sources: Iterable[str]) -> frozenset[str]:
        known = {s for s in sources if s in self.registry.apps or s == SYSTEM_SOURCE}
        if subscriber.public:
            known.discard(SYSTEM_SOURCE)
        return frozenset(known)

    async def set_sources(self, subscriber: Subscriber, sources: Iterable[str]) -> None:
        """Subscribe to exactly ``sources``; current states are offered at once."""
        wanted = self._allowed(subscriber, sources)
        async with self._lock:
            for source in subscriber.sources - wanted:
                await self._leave(subscriber, source)
            for source in wanted - subscriber.sources:
                feed = self._feeds.get(source)
                if feed is None:
                    feed = self._feeds[source] = Feed(source, self)
                    feed.publish()
                    feed.start()
                feed.subscribers.add(subscriber)
                if feed.message is not None:
                    subscriber.offer(source, feed.message, self.sensitive(source))
            subscriber.sources = wanted

    async def unsubscribe(self, subscriber: Subscriber) -> None:
        async with self._lock:
            for source in subscriber.sources:
                await self._leave(subscriber, source)
            subscriber.sources = frozenset()

    async def _leave(self, subscriber: Subscriber, source: str) -> None:
        subscriber.pending.pop(source, None)
        if not subscriber.pending:
            subscriber.ready.clear()
        feed = self._feeds.get(source)
        if feed is None:
            return
        feed.subscribers.discard(subscriber)
        if not feed.subscribers:
            del self._feeds[source]
            await feed.stop()

    async def close(self) -> None:
        async with self._lock:
            feeds, self._feeds = list(self._feeds.values()), {}
        for feed in feeds:
            await feed.stop()
