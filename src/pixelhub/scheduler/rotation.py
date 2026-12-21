"""Stepping through a playlist, one playlist at a time."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence


@dataclass(frozen=True, slots=True)
class Step:
    app: str
    seconds: float


class Rotation:
    """Which step of which playlist is on screen, and until when.

    Unavailable apps are skipped. Switching to another playlist starts it from
    the top (or on the app already showing, so an edit is seamless). After an
    interruption the interrupted step gets its full time again.
    """

    def __init__(self) -> None:
        self.playlist: str | None = None
        self.index: int | None = None
        self.deadline: datetime | None = None
        self._app: str | None = None

    def reset(self) -> None:
        self.playlist = self.index = self.deadline = self._app = None

    def step(
        self,
        playlist: str,
        steps: Sequence[Step],
        available: Collection[str],
        now: datetime,
        showing: str,
    ) -> int | None:
        """The index on screen at ``now``, advancing past an elapsed deadline; None if no
        step is available."""
        positions = [i for i, s in enumerate(steps) if s.app in available]
        if not positions:
            self.reset()
            return None
        index = self.index
        moved = index is not None and index < len(steps) and steps[index].app != self._app
        if (
            playlist != self.playlist
            or index is None
            or index not in positions
            or moved
            or self.deadline is None
        ):
            current = self._app if playlist == self.playlist and self._app else showing
            same = [i for i in positions if steps[i].app == current]
            index = same[0] if same else positions[0]
            self.deadline = now + timedelta(seconds=steps[index].seconds)
        elif now >= self.deadline:
            later = [i for i in positions if i > index]
            index = later[0] if later else positions[0]
            self.deadline = now + timedelta(seconds=steps[index].seconds)
        self.playlist, self.index, self._app = playlist, index, steps[index].app
        return index

    def following(self, steps: Sequence[Step], available: Collection[str]) -> str | None:
        """The app after the current step (None if it is the only one)."""
        if self.index is None:
            return None
        positions = [i for i, s in enumerate(steps) if s.app in available]
        later = [i for i in positions if i > self.index] or positions
        nxt = later[0] if later else None
        return steps[nxt].app if nxt is not None and nxt != self.index else None

    def peek(self, playlist: str, steps: Sequence[Step], available: Collection[str]) -> str:
        """What ``step`` would show, without advancing (while an interruption covers it).
        Call only when some step is available."""
        if playlist == self.playlist and self.index is not None and self.index < len(steps):
            return steps[self.index].app
        return next(s.app for s in steps if s.app in available)

    def skip(
        self, steps: Sequence[Step], available: Collection[str], now: datetime, delta: int
    ) -> int | None:
        """Move ``delta`` available steps forward (negative: back), wrapping, and give the
        new step its full time. None if the playlist has not started or nothing is available."""
        positions = [i for i, s in enumerate(steps) if s.app in available]
        if self.index is None or not positions:
            return None
        here = positions.index(self.index) if self.index in positions else 0
        index = positions[(here + delta) % len(positions)]
        self.index, self._app = index, steps[index].app
        self.deadline = now + timedelta(seconds=steps[index].seconds)
        return index

    def resume(self, playlist: str, steps: Sequence[Step], now: datetime) -> None:
        """Give the interrupted step its full time again, if that playlist is still on."""
        if playlist == self.playlist and self.index is not None and self.index < len(steps):
            self.deadline = now + timedelta(seconds=steps[self.index].seconds)
