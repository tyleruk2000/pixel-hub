"""How fresh an app's data is, judged once so every screen shows it the same way."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import IntEnum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pixelhub.sdk.context import DataSubscription


class DataState(IntEnum):
    """Ordered from best to worst, so combining takes the maximum."""

    OK = 0
    """Fresh data."""
    STALE = 1
    """Data older than its provider's ``stale_after``: shown with an age marker."""
    WAITING = 2
    """No data yet and no failure yet (just subscribed)."""
    ERROR = 3
    """No data, and the last attempt failed."""


@dataclass(frozen=True, slots=True)
class Freshness:
    """The data state of one subscription (or several, combined).

    ``age`` is the age of the snapshot (the oldest one when combined), ``None``
    without data. ``error`` is the provider's last error message, if the last
    attempt failed, even when older data is still being shown.
    """

    state: DataState
    age: timedelta | None = None
    simulated: bool = False
    error: str | None = None

    @property
    def has_data(self) -> bool:
        return self.state <= DataState.STALE

    @property
    def failure_label(self) -> str:
        """Public wording for known provider failures. Never echo exception text."""
        error = self.error or ""
        if error.startswith(("request timed out", "TimeoutError:")):
            return "Timed out"
        if error.startswith(("ConnectError:", "ConnectionError:")):
            return "No connection"
        if error.startswith(("HTTP 401 ", "HTTP 403 ")):
            return "Access denied"
        if error.startswith("HTTP 429 "):
            return "Rate limited"
        return "No data"

    @classmethod
    def of(cls, subscription: DataSubscription[Any] | None, now: datetime) -> Freshness:
        if subscription is None:
            return cls(DataState.WAITING)
        status = subscription.status()
        snapshot = subscription.snapshot
        if snapshot is None:
            failed = status.consecutive_failures > 0
            return cls(
                DataState.ERROR if failed else DataState.WAITING,
                simulated=status.source == "simulated",
                error=status.last_error,
            )
        return cls(
            DataState.STALE if snapshot.is_stale(now) else DataState.OK,
            snapshot.age(now),
            snapshot.simulated,
            status.last_error,
        )

    @classmethod
    def combine(cls, *parts: Freshness) -> Freshness:
        """The worst state, the oldest age, simulated if any part is."""
        if not parts:
            return cls(DataState.WAITING)
        ages = [p.age for p in parts if p.age is not None]
        errors = [p.error for p in parts if p.error]
        return cls(
            max(p.state for p in parts),
            max(ages) if ages else None,
            any(p.simulated for p in parts),
            errors[0] if errors else None,
        )


def format_age(age: timedelta) -> str:
    """Compact upper-case age for LED screens: ``45S``, ``14M``, ``3H``, ``2D``."""
    seconds = max(0, int(age.total_seconds()))
    if seconds < 60:  # noqa: PLR2004
        return f"{seconds}S"
    if seconds < 3600:  # noqa: PLR2004
        return f"{seconds // 60}M"
    if seconds < 86400:  # noqa: PLR2004
        return f"{seconds // 3600}H"
    return f"{seconds // 86400}D"
