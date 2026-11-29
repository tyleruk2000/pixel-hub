"""Passes and the ground track the satellite screens show, computed off the render path.

``compute`` is CPU work (SGP4 and searches), run by the app in a worker thread from
``update()``. Passes stay valid until the earliest predicted pass ends (then the
next one is searched for); the map's ground track is redrawn every 20 minutes.
Only the part that expired is recomputed, unless the elements changed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from pixelhub.apps.orbit import Observer
from pixelhub.apps.passes import (
    Orbit,
    Pass,
    PropagationError,
    TrackPoint,
    find_passes,
    ground_track,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pixelhub.providers.celestrak import Elements

HORIZON = timedelta(hours=48)
PASSES_PER_SATELLITE = 8
MAP_RECOMPUTE = timedelta(minutes=20)
TRACK_BEFORE = 0.5
"""Orbits of ground track drawn behind the satellite..."""
TRACK_AFTER = 1.0
"""...and ahead of it."""
TRACK_STEP = timedelta(seconds=30)


@dataclass(frozen=True, slots=True)
class Forecast:
    elements_key: tuple[tuple[int, datetime], ...]
    passes: tuple[Pass, ...]
    """Every satellite's upcoming passes, by rise time."""
    passes_until: datetime
    track_norad_id: int | None
    track: tuple[TrackPoint, ...]
    track_until: datetime
    failed: tuple[int, ...]
    """Satellites SGP4 could not propagate (decayed, or bad elements)."""

    def next_pass(self, norad_id: int, now: datetime) -> Pass | None:
        return next((p for p in self.passes if p.norad_id == norad_id and p.set >= now), None)


def elements_key(elements: Sequence[Elements]) -> tuple[tuple[int, datetime], ...]:
    return tuple((e.norad_id, e.epoch) for e in elements)


def _passes(
    elements: Sequence[Elements],
    observer: Observer,
    now: datetime,
    min_elevation: float,
    *,
    visible_only: bool,
) -> tuple[list[Pass], list[int]]:
    passes: list[Pass] = []
    failed: list[int] = []
    for e in elements:
        try:
            found = find_passes(
                Orbit(e),
                observer,
                now,
                now + HORIZON,
                min_elevation=min_elevation,
                limit=PASSES_PER_SATELLITE,
            )
        except PropagationError:
            failed.append(e.norad_id)
            continue
        passes.extend(p for p in found if p.visible or not visible_only)
    passes.sort(key=lambda p: p.rise)
    return passes, failed


def _track(elements: Sequence[Elements], now: datetime) -> list[TrackPoint]:
    if not elements:
        return []
    e = elements[0]
    start = now - e.period * TRACK_BEFORE
    try:
        return ground_track(Orbit(e), start, now + e.period * TRACK_AFTER, TRACK_STEP)
    except PropagationError:
        return []


def compute(
    elements: Sequence[Elements],
    observer: Observer | None,
    now: datetime,
    *,
    min_elevation: float,
    visible_only: bool,
    previous: Forecast | None = None,
) -> Forecast:
    """A fresh forecast, reusing whatever part of ``previous`` is still valid."""
    key = elements_key(elements)
    if previous is not None and previous.elements_key != key:
        previous = None
    if previous is not None and now < previous.passes_until:
        passes, failed = list(previous.passes), list(previous.failed)
    elif observer is not None:
        passes, failed = _passes(elements, observer, now, min_elevation, visible_only=visible_only)
    else:
        passes, failed = [], []
    if previous is not None and now < previous.track_until:
        track, track_until = list(previous.track), previous.track_until
    else:
        track, track_until = _track(elements, now), now + MAP_RECOMPUTE
    ends = sorted(p.set for p in passes if p.set > now)
    return Forecast(
        elements_key=key,
        passes=tuple(p for p in passes if p.set > now),
        passes_until=ends[0] if ends else now + HORIZON / 2,
        track_norad_id=elements[0].norad_id if track else None,
        track=tuple(track),
        track_until=track_until,
        failed=tuple(failed),
    )
