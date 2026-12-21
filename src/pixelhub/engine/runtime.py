"""Per-app lifecycle: start/stop around its sessions, the update loop, and health."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import logging
import math
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, TypeVar

from pixelhub.engine.tasks import cancel_and_wait, spawn
from pixelhub.render.themes import PanelTheme
from pixelhub.sdk import AppContext, AppStorage, HealthStatus, Preferences, UpdateContext

if TYPE_CHECKING:
    from pixelhub.clock import Clock
    from pixelhub.providers import ProviderKey, ProviderManager, Snapshot, Subscription
    from pixelhub.registry import InstalledApp
    from pixelhub.render import Canvas
    from pixelhub.sdk import AppAction, AppCache, DataSubscription, Provider, RenderContext
    from pixelhub.sdk.events import AppEvent
    from pixelhub.sdk.sources import JsonValue, SourceRef
    from pixelhub.sdk.topics import Closable, TopicLink

T = TypeVar("T")

log = logging.getLogger(__name__)

ErrorListener = Callable[[str, str], None]
"""Called with ``(app_id, message)`` when an app newly fails to start, update or render."""


@dataclass(slots=True)
class RenderEnvironment:
    """Display-wide values every session reads at render time; changed live by the hub."""

    brightness: int = 100
    preferences: Preferences = field(default_factory=Preferences)
    theme: PanelTheme = "instrument"
    overlay: Overlay | None = None
    """Drawn over every app's frame after it renders (the takeover announcement)."""


Overlay = Callable[["Canvas", "RenderContext", str], None]
"""``(canvas, ctx, app_id)``: draws on top of a rendered frame; must be cheap and pure."""


def _no_secrets(_name: str) -> str | None:
    return None


def _no_events(_event: AppEvent) -> None:
    return None


def _no_topic_link() -> TopicLink | None:
    return None


@dataclass(frozen=True, slots=True)
class AppServices:
    """What ``AppContext`` hands to apps: shared data providers, stored credentials and
    the scheduler's event intake."""

    providers: ProviderManager | None = None
    secrets: Callable[[str], str | None] = _no_secrets
    events: Callable[[AppEvent], None] = _no_events
    sources: Callable[[SourceRef], Provider[JsonValue]] | None = None
    """Resolves an app's ``SourceRef`` (MQTT, Home Assistant, custom sources)."""
    storage: Callable[[str], AppStorage] | None = None
    """Each app's persistent key/value store (``ctx.storage``); memory only without."""
    cache: Callable[[str], AppCache] | None = None
    """Each app's cache directory (``ctx.cache``)."""
    media: Callable[[str], bytes | None] | None = None
    topics: Callable[[], TopicLink | None] | None = None
    """The shared MQTT connection for ``ctx.watch_topics`` (``sdk.topics``)."""


class AppStartError(RuntimeError):
    """The app's ``start()`` or first ``update()`` raised."""


class ActionUnavailableError(RuntimeError):
    """The action exists but is not offered now (its ``when`` state is false)."""


def next_boundary(now: datetime, interval: float) -> datetime:
    """The first multiple of ``interval`` seconds since the Unix epoch after ``now``."""
    ticks = math.floor(now.timestamp() / interval) + 1
    return datetime.fromtimestamp(ticks * interval, tz=UTC)


class AppRuntime:
    """Runs one app instance while at least one render session uses it.

    The first session triggers ``start()`` and an initial ``update()``; further
    updates run every ``manifest.refresh_interval`` on their own task, outside
    the render path. When the last session leaves, updates stop and ``stop()``
    is awaited. ``replace`` swaps in a reconfigured instance without the
    sessions noticing anything but new frames.
    """

    def __init__(
        self,
        app: InstalledApp,
        clock: Clock,
        env: RenderEnvironment,
        on_error: ErrorListener | None = None,
        services: AppServices | None = None,
        *,
        storage_id: str | None = None,
    ) -> None:
        self.app = app
        self.revision = secrets.token_hex(16)
        self._clock = clock
        self._env = env
        self._on_error = on_error
        self._services = services or AppServices()
        storage = self._services.storage
        self._storage_id = storage_id or app.manifest.id
        self.storage = storage(self._storage_id) if storage is not None else AppStorage()
        self._action_lock = asyncio.Lock()
        self._credentials: set[str] = set()
        self._source_modes: dict[str, bool] = {}
        self._subscriptions: list[Subscription[Any]] = []
        self._watches: list[Closable] = []
        self.provider_keys: tuple[ProviderKey, ...] = ()
        """Provider keys the app subscribed to in its current (or last) run."""
        self._lock = asyncio.Lock()
        self._listeners: set[Callable[[], None]] = set()
        self._update_task: asyncio.Task[None] | None = None
        self._start_error: str | None = None
        self._update_error: str | None = None
        self._render_error: str | None = None

    @property
    def app_id(self) -> str:
        return self.app.manifest.id

    @property
    def running(self) -> bool:
        return bool(self._listeners)

    @property
    def failed(self) -> bool:
        """The current instance failed to start; sessions show an error card."""
        return self._start_error is not None

    async def acquire(self, wake: Callable[[], None]) -> None:
        """Register a session (its wake-up callback); starts the app if it is the first."""
        async with self._lock:
            if not self._listeners:
                await self._start()
            self._listeners.add(wake)

    async def release(self, wake: Callable[[], None]) -> None:
        async with self._lock:
            self._listeners.discard(wake)
            if not self._listeners:
                await self._stop()

    async def replace(self, app: InstalledApp) -> None:
        """Switch to ``app`` (a new instance); restarts it in place if it is running."""
        async with self._action_lock, self._lock:
            if self._listeners:
                await self._stop()
            self.app = app
            self.revision = secrets.token_hex(16)
            self._start_error = self._update_error = self._render_error = None
            if self._listeners:
                # A failure is recorded in health; the sessions then render the error card.
                with contextlib.suppress(AppStartError):
                    await self._start()
        self.request_render()

    async def restart(self) -> None:
        """Stop and start the running instance again (it re-reads preferences and secrets)."""
        await self.replace(self.app)

    def _is_simulated(self, provider_id: str) -> bool:
        # Record startup decisions even when they prevent a subscription altogether.
        manager = self._services.providers
        simulated = manager is not None and manager.is_simulated(provider_id)
        self._source_modes[provider_id] = simulated
        return simulated

    def simulation_changed(self) -> bool:
        manager = self._services.providers
        return manager is not None and any(
            manager.is_simulated(pid) != mode for pid, mode in self._source_modes.items()
        )

    def _secret(self, name: str) -> str | None:
        # Record names only. A missing credential can also affect a provider's mode.
        self._credentials.add(name)
        return self._services.secrets(name)

    def _subscribe(
        self, provider: Provider[T], on_change: Callable[[Snapshot[T]], None] | None
    ) -> DataSubscription[T]:
        if self._services.providers is None:
            raise RuntimeError("no provider manager is configured")
        subscription = self._services.providers.subscribe(
            provider, on_change, credentials=self._credentials
        )
        self._subscriptions.append(subscription)
        if subscription.key not in self.provider_keys:
            self.provider_keys = (*self.provider_keys, subscription.key)
        return subscription

    def _close_subscriptions(self) -> None:
        """Safety net: apps should close their own subscriptions in ``stop()``. Topic
        watches (``ctx.watch_topics``) are always closed here."""
        subscriptions, self._subscriptions = self._subscriptions, []
        for subscription in subscriptions:
            subscription.close()
        watches, self._watches = self._watches, []
        for watch in watches:
            watch.close()

    def _app_context(self, source: str = "start") -> AppContext:
        cache = self._services.cache
        context = AppContext(
            self._clock.now(),
            self._env.preferences,
            self.request_render,
            self._subscribe,
            self._secret,
            self.app.manifest.required_providers,
            self._services.events,
            self.app_id,
            storage=self.storage,
            media=self._services.media if self.app_id == "pixel_studio" else None,
            cache=cache(self._storage_id) if cache is not None else None,
            source=source,
            _topic_link=self._services.topics or _no_topic_link,
            _track=self._watches.append,
            is_simulated=self._is_simulated,
        )
        if self._services.sources is None:
            return context
        return dataclasses.replace(context, _resolve_source=self._services.sources)

    async def run_action(
        self, action: AppAction, source: str, *, revision: str | None = None
    ) -> None:
        """Run ``action`` on the instance, starting the app for the duration if no display
        shows it. Raises ``AppStartError``, ``ActionUnavailableError`` or the app's
        ``ActionError``."""

        def hold() -> None:
            """This action's own listener: keeps the app running while it runs."""

        await self.acquire(hold)
        try:
            async with self._action_lock:
                if revision is not None and revision != self.revision:
                    raise ActionUnavailableError("App settings changed. Review the controls again.")
                plugin = self.app.plugin
                if not action.available(plugin.state()):
                    raise ActionUnavailableError(f"{action.label} is not available now")
                await plugin.on_action(action.id, self._app_context(source))
        finally:
            await self.release(hold)
        self.request_render()

    async def _start(self) -> None:
        plugin = self.app.plugin
        self._credentials.clear()
        self._source_modes.clear()
        self.provider_keys = ()
        self._start_error = None
        try:
            await plugin.start(self._app_context())
            await plugin.update(self._update_context())
        except asyncio.CancelledError:
            # The last display left while its app was acquiring subscriptions or watches.
            await self._stop()
            raise
        except Exception as exc:
            self._close_subscriptions()
            self._start_error = f"start failed: {exc!r}"
            log.exception("app %s failed to start", self.app_id, extra=self._log_extra)
            self._report(self._start_error)
            raise AppStartError(self._start_error) from exc
        self._update_error = None
        interval = self.app.manifest.refresh_interval
        if interval is not None:
            self._update_task = spawn(
                self._update_loop(interval), name=f"pixelhub-update-{self.app_id}"
            )
        log.info("app %s started", self.app_id, extra=self._log_extra)

    async def _stop(self) -> None:
        if self._update_task is not None:
            task, self._update_task = self._update_task, None
            await cancel_and_wait(task)
        if self._start_error is None:
            try:
                await self.app.plugin.stop()
            except Exception:
                log.exception("app %s raised in stop()", self.app_id, extra=self._log_extra)
        self._close_subscriptions()
        try:
            await self.storage.flush()
        except Exception:  # a storage failure is logged by the store; the app is stopped
            log.exception("app %s: saving its storage failed", self.app_id, extra=self._log_extra)
        log.info("app %s stopped", self.app_id, extra=self._log_extra)

    async def _update_loop(self, interval: float) -> None:
        while True:
            await self._clock.sleep_until(next_boundary(self._clock.now(), interval))
            try:
                await self.app.plugin.update(self._update_context())
            except Exception as exc:
                message = f"update failed: {exc!r}"
                if message != self._update_error:
                    log.exception("app %s update failed", self.app_id, extra=self._log_extra)
                    self._report(message)
                self._update_error = message
            else:
                self._update_error = None

    def _update_context(self) -> UpdateContext:
        return UpdateContext(self._clock.now(), self.request_render, self._env.preferences)

    @property
    def _log_extra(self) -> dict[str, str]:
        return {"app_id": self.app_id}

    def _report(self, message: str) -> None:
        if self._on_error is not None:
            self._on_error(self.app_id, message)

    def request_render(self) -> None:
        """Wake every session of this app."""
        for wake in list(self._listeners):
            wake()

    def record_render(self, error: Exception | None) -> bool:
        """Record a render outcome; returns True if this is a new error worth logging."""
        if error is None:
            self._render_error = None
            return False
        message = f"render failed: {error!r}"
        is_new = message != self._render_error
        self._render_error = message
        if is_new:
            self._report(message)
        return is_new

    def health(self) -> HealthStatus:
        if self._start_error is not None:
            return HealthStatus.failed(self._start_error)
        errors = [e for e in (self._render_error, self._update_error) if e is not None]
        if errors:
            return HealthStatus.degraded("; ".join(errors))
        try:
            return self.app.plugin.health()
        except Exception as exc:
            log.exception("app %s raised in health()", self.app_id, extra=self._log_extra)
            return HealthStatus.degraded(f"health() failed: {exc!r}")
