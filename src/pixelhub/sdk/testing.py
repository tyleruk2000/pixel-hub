"""Helpers for testing apps without a server, a network or real time.

```python
tester = AppTester(MyApp(MyApp.Config()), now=NOW, data={"open-meteo": reading})
await tester.start()
canvas = tester.render(128, 64)
```

``data`` maps a provider id to what its subscription holds: a value (wrapped in
a fresh live snapshot taken at ``now``), a ``Snapshot`` (to control age and
source), ``None`` (no data yet) or an ``Exception`` (no data, the fetch failed).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Generic, TypeVar

from pixelhub.providers import (
    SIMULATED,
    Provider,
    ProviderKey,
    ProviderState,
    ProviderStatus,
    Snapshot,
    describe_error,
)
from pixelhub.render import Canvas
from pixelhub.sdk.actions import ActionError
from pixelhub.sdk.context import AppContext, Preferences, RenderContext, UpdateContext
from pixelhub.sdk.plugin import AppPlugin
from pixelhub.sdk.profiles import RenderProfile
from pixelhub.sdk.storage import AppCache, AppStorage

if TYPE_CHECKING:
    from pixelhub.devices.capabilities import DisplayCapabilities

T = TypeVar("T")

DEFAULT_STALE_AFTER = timedelta(hours=1)


def snapshot(
    value: T,
    fetched_at: datetime,
    *,
    simulated: bool = False,
    stale_after: timedelta = DEFAULT_STALE_AFTER,
    source: str = "live",
) -> Snapshot[T]:
    """A snapshot as a provider would produce it."""
    return Snapshot(value, fetched_at, SIMULATED if simulated else source, stale_after)


class StaticSubscription(Generic[T]):
    """A subscription whose data is fixed by the test (``set`` replaces it)."""

    def __init__(self, provider: Provider[T], data: object, now: Callable[[], datetime]) -> None:
        self.provider = provider
        self._now = now
        self.closed = False
        self._snapshot: Snapshot[T] | None = None
        self._error: str | None = None
        self.set(data)

    def set(self, data: object) -> None:
        self._error = None
        if isinstance(data, Exception):
            self._snapshot = None
            self._error = describe_error(data)
        elif data is None or isinstance(data, Snapshot):
            self._snapshot = data
        else:
            self._snapshot = Snapshot(data, self._now(), "live", self.provider.stale_after)  # type: ignore[arg-type]

    @property
    def key(self) -> ProviderKey:
        return self.provider.key

    @property
    def snapshot(self) -> Snapshot[T] | None:
        return self._snapshot

    def status(self) -> ProviderStatus:
        snap = self._snapshot
        now = self._now()
        stale = snap is not None and snap.is_stale(now)
        if self._error is not None:
            state = ProviderState.ERROR
        elif snap is None:
            state = ProviderState.PENDING
        else:
            state = ProviderState.STALE if stale else ProviderState.OK
        return ProviderStatus(
            key=str(self.key),
            provider_id=self.provider.id,
            state=state,
            source=snap.source if snap is not None else self.provider.source,
            subscribers=0 if self.closed else 1,
            stale=stale,
            last_success=snap.fetched_at if snap is not None else None,
            last_attempt=now,
            last_error=self._error,
            consecutive_failures=1 if self._error else 0,
            next_attempt=None,
        )

    def close(self) -> None:
        self.closed = True


@dataclass
class AppTester:
    """Runs one app's lifecycle and renders frames with fixed data and time."""

    app: AppPlugin[Any]
    now: datetime
    preferences: Preferences = field(default_factory=Preferences)
    data: Mapping[str, object] = field(default_factory=dict)
    secrets: Mapping[str, str] = field(default_factory=dict)
    subscriptions: dict[str, StaticSubscription[Any]] = field(default_factory=dict)
    render_requests: int = 0
    storage: AppStorage = field(default_factory=AppStorage)
    """``ctx.storage``, kept across ``stop``/``start`` as PixelHub keeps it across restarts."""
    cache: AppCache | None = None

    def _request_render(self) -> None:
        self.render_requests += 1

    def _subscribe(
        self, provider: Provider[T], on_change: Callable[[Snapshot[T]], None] | None
    ) -> StaticSubscription[T]:
        del on_change  # static data never changes by itself
        sub = StaticSubscription(provider, self.data.get(provider.id), lambda: self.now)
        self.subscriptions[provider.id] = sub
        return sub

    def context(self) -> AppContext:
        return AppContext(
            self.now,
            self.preferences,
            self._request_render,
            self._subscribe,
            self.secrets.get,
            self.app.manifest.required_providers,
            storage=self.storage,
            cache=self.cache,
        )

    async def action(self, action_id: str) -> None:
        """Run an action as the engine does: it must be declared and offered now."""
        action = self.app.manifest.action(action_id)
        if action is None:
            raise LookupError(f"{self.app.manifest.id} declares no action {action_id!r}")
        if not action.available(self.app.state()):
            raise ActionError(f"{action.label} is not available now")
        await self.app.on_action(action_id, dataclasses.replace(self.context(), source="api"))

    async def start(self) -> None:
        """``start(ctx)`` then one ``update`` (as the engine does)."""
        await self.app.start(self.context())
        await self.app.update(UpdateContext(self.now, self._request_render, self.preferences))

    async def stop(self) -> None:
        await self.app.stop()

    def render(
        self,
        width: int,
        height: int,
        now: datetime | None = None,
        *,
        profile: RenderProfile = RenderProfile.MATRIX,
        capabilities: DisplayCapabilities | None = None,
    ) -> Canvas:
        """One frame; ``profile`` selects a native e-paper or colour layout."""
        canvas = Canvas(width, height)
        ctx = self.render_context(width, height, now, profile=profile, capabilities=capabilities)
        self.app.render(canvas, ctx)
        return canvas

    def render_context(
        self,
        width: int,
        height: int,
        now: datetime | None = None,
        *,
        profile: RenderProfile = RenderProfile.MATRIX,
        capabilities: DisplayCapabilities | None = None,
    ) -> RenderContext:
        """The context ``render`` uses (for ``next_change`` and ``on_input`` tests)."""
        return RenderContext(
            now or self.now,
            width,
            height,
            100,
            self._request_render,
            self.preferences,
            profile=profile,
            capabilities=capabilities,
        )
