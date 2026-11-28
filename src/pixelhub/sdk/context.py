"""Contexts passed to app callbacks."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from typing import Literal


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

    def __post_init__(self) -> None:
        _require_aware(self.now)

    def request_render(self) -> None:
        """Render this session again as soon as possible (e.g. for animation)."""
        self._request_render()
