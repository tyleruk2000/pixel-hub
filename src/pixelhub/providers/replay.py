"""Playback of recorded, timestamped samples against the injected clock.

Used for simulated sources built from recordings and for historical playback
(e.g. a past race replayed at the speed of the broadcast, ``delay`` behind it).

Recording time and wall time are related by::

    position(now) = origin + (now - started_at - delay) * speed

where ``origin`` is the first sample's timestamp unless given.
"""

from __future__ import annotations

import bisect
from collections.abc import AsyncIterator, Iterable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Generic, TypeVar

if TYPE_CHECKING:
    from pixelhub.providers.manager import Clock

T = TypeVar("T")


def _require_aware(name: str, value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


class Replay(Generic[T]):
    """Recorded ``(timestamp, value)`` samples played back from ``started_at``.

    ``delay`` (playback lags by this much wall time) may be changed while
    playing, e.g. to line data up with a delayed broadcast.
    """

    def __init__(
        self,
        samples: Iterable[tuple[datetime, T]],
        *,
        started_at: datetime,
        speed: float = 1.0,
        delay: timedelta = timedelta(0),
        origin: datetime | None = None,
    ) -> None:
        if speed <= 0:
            raise ValueError("speed must be positive")
        _require_aware("started_at", started_at)
        ordered = sorted(samples, key=lambda sample: sample[0])
        for timestamp, _ in ordered:
            _require_aware("sample timestamp", timestamp)
        self._times = [timestamp for timestamp, _ in ordered]
        self._values = [value for _, value in ordered]
        if origin is None and not self._times:
            raise ValueError("origin is required when there are no samples")
        self.origin = origin if origin is not None else self._times[0]
        self.started_at = started_at
        self.speed = speed
        self.delay = delay

    def __len__(self) -> int:
        return len(self._times)

    def position(self, now: datetime) -> datetime:
        """Recording time being shown at wall time ``now``."""
        return self.origin + (now - self.started_at - self.delay) * self.speed

    def wall_time(self, timestamp: datetime) -> datetime:
        """Wall time at which the sample stamped ``timestamp`` becomes current."""
        return self.started_at + self.delay + (timestamp - self.origin) / self.speed

    def _index(self, now: datetime) -> int:
        """Index of the latest sample due at ``now``, or -1."""
        return bisect.bisect_right(self._times, self.position(now)) - 1

    def latest(self, now: datetime) -> tuple[datetime, T] | None:
        """The most recent sample due at ``now``; None before the first one."""
        index = self._index(now)
        return (self._times[index], self._values[index]) if index >= 0 else None

    def finished(self, now: datetime) -> bool:
        return not self._times or self.position(now) >= self._times[-1]

    async def play(self, clock: Clock) -> AsyncIterator[tuple[datetime, T]]:
        """Yield the current sample (if any) now, then each later one when it is due.

        Sleeps with ``clock.sleep_until``; never busy-waits. Ends after the last sample.
        """
        index = max(self._index(clock.now()), 0)
        while index < len(self._times):
            due = self.wall_time(self._times[index])
            if due > clock.now():
                await clock.sleep_until(due)
                continue  # recompute: ``delay`` may have changed while we slept
            yield self._times[index], self._values[index]
            index += 1
