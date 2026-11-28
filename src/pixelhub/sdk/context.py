"""Contexts passed to app callbacks."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime


def _require_aware(now: datetime) -> None:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("context time must be timezone-aware")


@dataclass(frozen=True, slots=True)
class UpdateContext:
    """Passed to ``AppPlugin.update``; independent of any display size."""

    now: datetime
    _request_render: Callable[[], None] = field(repr=False)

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

    def __post_init__(self) -> None:
        _require_aware(self.now)

    def request_render(self) -> None:
        """Render this session again as soon as possible (e.g. for animation)."""
        self._request_render()
