"""Keep only recent numeric samples, scoped by display and tile configuration."""

from __future__ import annotations

import hashlib
from collections import deque
from datetime import timedelta
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pixelhub.apps.tiles_model import HISTORY_POINTS

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.apps.tiles_model import Tile
    from pixelhub.sdk.storage import AppStorage


class _Points(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    points: list[tuple[float, float]] = Field(max_length=HISTORY_POINTS)


class TileHistory:
    def __init__(self, tile: Tile) -> None:
        self.window = timedelta(minutes=tile.history_minutes).total_seconds()
        self._points: deque[tuple[float, float]] = deque(maxlen=HISTORY_POINTS)
        self._storage: AppStorage | None = None
        self._simulated = False
        self.key = "spark." + hashlib.sha256(tile.model_dump_json().encode()).hexdigest()[:40]

    def attach(self, storage: AppStorage) -> None:
        self._storage = storage
        raw = storage.get(self.key)
        if raw is None:
            return
        try:
            self._points.extend(_Points.model_validate(raw).points)
        except ValidationError:
            storage.delete(self.key)

    def values(self, now: datetime, *, simulated: bool) -> tuple[float, ...]:
        if simulated != self._simulated:
            return ()
        at = now.timestamp()
        return tuple(value for when, value in self._points if 0 <= at - when < self.window)

    def sample(self, now: datetime, number: float | None, *, simulated: bool) -> None:
        at = now.timestamp()
        if simulated != self._simulated:
            self._points.clear()
            self._simulated = simulated
            if self._storage is not None and not simulated:
                self.attach(self._storage)
        before = len(self._points)
        while self._points and self._points[0][0] <= at - self.window:
            self._points.popleft()
        while self._points and self._points[-1][0] > at:
            self._points.pop()
        due = not self._points or at - self._points[-1][0] >= self.window / HISTORY_POINTS
        added = number is not None and due
        if number is not None and due:
            self._points.append((at, number))
        if self._storage is not None and not simulated and (added or len(self._points) != before):
            if self._points:
                self._storage.set(self.key, {"points": [[t, v] for t, v in self._points]})
            else:
                self._storage.delete(self.key)
