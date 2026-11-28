"""Timestamped, immutable views of provider data."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Generic, TypeVar

T = TypeVar("T")

SIMULATED = "simulated"
"""``Snapshot.source`` of data produced by a provider's simulated source."""

_ZERO = timedelta(0)


@dataclass(frozen=True, slots=True)
class Snapshot(Generic[T]):
    """The latest value a provider produced, and when.

    Snapshots are replaced, never mutated. ``value`` should itself be immutable
    (a frozen Pydantic model, a tuple, a frozen dataclass): it is shared by every
    app subscribed to the same provider key.
    """

    value: T
    fetched_at: datetime
    """When the value was obtained; timezone-aware."""
    source: str
    """Where it came from: the provider's ``source`` label, or ``"simulated"``."""
    stale_after: timedelta
    """Copied from the provider so apps can judge freshness without it."""

    def __post_init__(self) -> None:
        if self.fetched_at.tzinfo is None or self.fetched_at.utcoffset() is None:
            raise ValueError("fetched_at must be timezone-aware")

    @property
    def simulated(self) -> bool:
        """True if this is simulated data (UIs show a SIM badge)."""
        return self.source == SIMULATED

    def age(self, now: datetime) -> timedelta:
        """How old the value is at ``now``; never negative (clock skew clamps to zero)."""
        return max(now - self.fetched_at, _ZERO)

    def is_stale(self, now: datetime) -> bool:
        """True once the value is older than ``stale_after``: render a stale marker."""
        return self.age(now) > self.stale_after
