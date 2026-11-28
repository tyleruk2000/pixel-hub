"""Injectable time sources. The engine never reads the system clock directly."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime:
        """Current time, timezone-aware."""
        ...

    async def sleep_until(self, deadline: datetime) -> None:
        """Return once ``now() >= deadline`` (or immediately if it already is)."""
        ...


class SystemClock:
    """Wall-clock time in UTC."""

    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep_until(self, deadline: datetime) -> None:
        # Loop because the event loop's monotonic timer and the wall clock can disagree
        # by a little; waking early would render the previous second twice.
        while (remaining := (deadline - self.now()).total_seconds()) > 0:  # noqa: ASYNC110
            await asyncio.sleep(remaining)


class FixedClock:
    """Time frozen at ``at``; sleeps take real time as if the clock were running.

    Used for ``PIXELHUB_FIXED_TIME`` (deterministic demos and end-to-end tests) and
    ``pixelhub render --at``.
    """

    def __init__(self, at: datetime) -> None:
        if at.tzinfo is None:
            raise ValueError("fixed time must be timezone-aware")
        self._at = at

    def now(self) -> datetime:
        return self._at

    async def sleep_until(self, deadline: datetime) -> None:
        remaining = (deadline - self._at).total_seconds()
        if remaining > 0:
            await asyncio.sleep(remaining)
