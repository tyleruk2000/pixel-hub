"""Contexts passed to app callbacks."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from typing import TYPE_CHECKING, Literal, Protocol, TypeVar

from pixelhub.sdk.events import AppEvent, PriorityName
from pixelhub.sdk.profiles import RenderProfile
from pixelhub.sdk.storage import AppCache, AppStorage
from pixelhub.sdk.topics import (
    DEFAULT_QUEUE,
    MQTT_PROVIDER,
    Closable,
    TopicLink,
    TopicMessage,
    TopicWatch,
)

if TYPE_CHECKING:
    from pydantic import JsonValue

    from pixelhub.devices.capabilities import DisplayCapabilities
    from pixelhub.providers import Provider, ProviderKey, ProviderStatus, Snapshot
    from pixelhub.sdk.sources import SourceRef

T = TypeVar("T")


def _require_aware(now: datetime) -> None:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("context time must be timezone-aware")


@dataclass(frozen=True, slots=True)
class Location:
    name: str
    latitude: float
    longitude: float


@dataclass(frozen=True, slots=True)
class Preferences:
    """System-wide settings an app may follow unless its own config overrides them.

    Set by the owner in the web UI; apps read them from ``ctx.preferences`` and
    never from globals.
    """

    timezone: tzinfo | None = None
    """None means the host's local zone."""
    hour_format: Literal[12, 24] = 24
    units: Literal["metric", "imperial"] = "metric"
    location: Location | None = None
    """None until the owner sets a latitude and longitude."""

    def localize(self, now: datetime) -> datetime:
        """``now`` in the configured zone (or the host's local zone)."""
        return now.astimezone(self.timezone) if self.timezone is not None else now.astimezone()


DEFAULT_PREFERENCES = Preferences()


@dataclass(frozen=True, slots=True)
class UpdateContext:
    """Passed to ``AppPlugin.update``; independent of any display size."""

    now: datetime
    _request_render: Callable[[], None] = field(repr=False)
    preferences: Preferences = DEFAULT_PREFERENCES

    def __post_init__(self) -> None:
        _require_aware(self.now)

    def request_render(self) -> None:
        """Re-render every running session of this app now, not at the next boundary."""
        self._request_render()


@dataclass(frozen=True, slots=True)
class RenderContext:
    """Passed to ``AppPlugin.render``. ``now`` is injected: never read the system clock."""

    now: datetime
    width: int
    height: int
    brightness: int
    """Display brightness 0-100. Informational: adapters apply it, apps need not."""
    _request_render: Callable[[], None] = field(repr=False)
    preferences: Preferences = DEFAULT_PREFERENCES
    profile: RenderProfile = RenderProfile.MATRIX
    """How to draw: one of the profiles in ``manifest.profiles`` (always ``matrix`` for apps
    that list no others; the server scales that layout for other displays)."""
    capabilities: DisplayCapabilities | None = None
    """The display this session was started for, if it is not the main display. Sessions
    are shared by every display of the same size and profile: draw for the profile and
    size, and use capabilities only as hints (``colour``, ``touch``)."""

    def __post_init__(self) -> None:
        _require_aware(self.now)

    def request_render(self) -> None:
        """Render this session again as soon as possible (e.g. for animation)."""
        self._request_render()


class DataSubscription(Protocol[T]):
    """An app's handle on one provider's shared data (see ``AppContext.subscribe``)."""

    @property
    def key(self) -> ProviderKey: ...

    @property
    def snapshot(self) -> Snapshot[T] | None:
        """The latest value with its age and source, or None before any data arrived."""
        ...

    def status(self) -> ProviderStatus:
        """Fetch health: state, last success, next attempt, last error."""
        ...

    def close(self) -> None:
        """Unsubscribe (idempotent). The engine also closes leftovers after ``stop()``."""
        ...


class Subscriber(Protocol):
    def __call__(
        self, provider: Provider[T], on_change: Callable[[Snapshot[T]], None] | None, /
    ) -> DataSubscription[T]: ...


class _NoProviders:
    def __call__(
        self, provider: Provider[T], on_change: Callable[[Snapshot[T]], None] | None
    ) -> DataSubscription[T]:
        del on_change
        raise RuntimeError(f"no data providers here (subscribing to {provider.id!r})")


def _no_secrets(_name: str) -> str | None:
    return None


def _live(_provider_id: str) -> bool:
    return False


def _no_events(_event: AppEvent) -> None:
    return None


def _no_topics() -> TopicLink | None:
    return None


def _untracked(_watch: Closable) -> None:
    return None


def _no_sources(ref: SourceRef) -> Provider[JsonValue]:
    raise RuntimeError(f"no live data sources here (resolving {ref.kind!r})")


@dataclass(frozen=True, slots=True)
class AppContext:
    """Passed to ``AppPlugin.start``: where an app gets its data and credentials.

    ``subscribe`` shares a provider's data with every other app that uses the same
    provider key; new data re-renders the app. ``secret`` reads a credential the
    owner stored under Settings -> API credentials. Both are only for ``start``:
    keep the returned subscription and read ``subscription.snapshot`` in
    ``render``/``update``/``state``; close it in ``stop``.
    """

    now: datetime
    preferences: Preferences
    _request_render: Callable[[], None] = field(repr=False)
    _subscribe: Subscriber = field(default_factory=_NoProviders, repr=False)
    _secret: Callable[[str], str | None] = field(default=_no_secrets, repr=False)
    required_providers: tuple[str, ...] = ()
    """From the manifest; subscribing to any other provider id is refused."""
    _emit_event: Callable[[AppEvent], None] = field(default=_no_events, repr=False)
    app_id: str = "app"
    """The app this context belongs to (the ``source`` of the events it emits)."""
    _resolve_source: Callable[[SourceRef], Provider[JsonValue]] = field(
        default=_no_sources, repr=False
    )
    storage: AppStorage = field(default_factory=AppStorage)
    """Small JSON values that survive restarts (``pixelhub.sdk.storage``). The same
    object for every instance of the app, so a settings change keeps what was stored."""
    cache: AppCache | None = None
    """A size-capped directory for larger files; None where PixelHub has no data
    directory (``pixelhub render``, tests without one)."""
    source: str = "start"
    """Why the context was made: ``start``, or for ``on_action`` where the action came
    from (``api``, ``mqtt``, ``input``)."""
    _topic_link: Callable[[], TopicLink | None] = field(default=_no_topics, repr=False)
    media: Callable[[str], bytes | None] | None = None
    _track: Callable[[Closable], None] = field(default=_untracked, repr=False)
    is_simulated: Callable[[str], bool] = field(default=_live, repr=False)
    """Effective mode for a provider, including overrides. Check in start() when
    choosing a demo before a credential or source has been configured."""

    @property
    def all_simulated(self) -> bool:
        """Whether every declared provider is in simulation mode."""
        return bool(self.required_providers) and all(
            map(self.is_simulated, self.required_providers)
        )

    def __post_init__(self) -> None:
        _require_aware(self.now)

    def subscribe(
        self, provider: Provider[T], *, render_on_change: bool = True
    ) -> DataSubscription[T]:
        """Share ``provider``'s data. Its id must be listed in ``manifest.required_providers``.

        With ``render_on_change`` (the default) every new snapshot re-renders the app.
        """
        if provider.id not in self.required_providers:
            raise ValueError(
                f"provider {provider.id!r} is not in the manifest's required_providers"
            )
        on_change: Callable[[Snapshot[T]], None] | None = (
            (lambda _snapshot: self._request_render()) if render_on_change else None
        )
        return self._subscribe(provider, on_change)

    def subscribe_source(
        self, ref: SourceRef, *, render_on_change: bool = True
    ) -> DataSubscription[JsonValue]:
        """Share an owner-configured source (MQTT topic, Home Assistant entity, custom
        source): PixelHub resolves ``ref`` with the connection set up under Settings. The
        provider id it resolves to (``pixelhub.sdk.sources.SOURCE_PROVIDERS``) must be in
        ``manifest.required_providers``. Raises ``LookupError`` for an unknown custom
        source."""
        return self.subscribe(self._resolve_source(ref), render_on_change=render_on_change)

    def topic_link(self) -> TopicLink:
        """PixelHub's shared MQTT connection (``pixelhub.sdk.topics``), for apps that need
        every message on a topic filter. ``"mqtt"`` must be in ``required_providers``.
        Raises ``RuntimeError`` where PixelHub has no MQTT client (tests, ``render``)."""
        if MQTT_PROVIDER not in self.required_providers:
            raise ValueError("'mqtt' is not in the manifest's required_providers")
        link = self._topic_link()
        if link is None:
            raise RuntimeError("no MQTT connection here")
        return link

    def watch_topics(
        self,
        topic_filter: str,
        on_message: Callable[[TopicMessage], None] | None = None,
        *,
        raw: bool = False,
        maxsize: int = DEFAULT_QUEUE,
    ) -> TopicWatch:
        """Every message on ``topic_filter`` (``+``/``#`` allowed): to ``on_message``, or
        queued for ``async for`` (``maxsize``, oldest dropped). ``raw`` adds the payload
        bytes. Closed automatically when the app stops. See ``pixelhub.sdk.topics``."""
        watch = TopicWatch(topic_filter, on_message, maxsize=maxsize)
        watch.attach(self.topic_link().watch(topic_filter, watch.deliver, raw=raw))
        self._track(watch)
        return watch

    def secret(self, name: str) -> str | None:
        """The stored credential ``name``, or None if the owner has not set it.

        Never log it, put it in ``state()`` or draw it. Read it in ``start``: a change
        made in the web UI restarts running apps.
        """
        return self._secret(name)

    def emit_event(
        self,
        kind: str,
        title: str,
        *,
        detail: str | None = None,
        priority: int | PriorityName = "normal",
        hold_s: int | None = None,
        dedupe_key: str | None = None,
    ) -> None:
        """Tell the scheduler something happened (``kind`` is a slug such as ``overhead``).

        The owner's event triggers decide whether it interrupts the display. Safe to
        call from ``update`` or a subscription callback, as often as data arrives:
        repeats with the same ``dedupe_key`` extend one interruption. Raises
        ``pydantic.ValidationError`` for invalid values.
        """
        self._emit_event(
            AppEvent(
                source=self.app_id,
                kind=kind,
                title=title,
                detail=detail,
                priority=priority,
                hold_s=hold_s,
                dedupe_key=dedupe_key,
            )
        )

    def request_render(self) -> None:
        self._request_render()
