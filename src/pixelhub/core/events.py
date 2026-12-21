"""A bounded ring of recent events, with live fan-out to subscribers."""

from __future__ import annotations

import asyncio
import itertools
from collections import deque
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

if TYPE_CHECKING:
    from collections.abc import Callable

EventKind = Literal[
    "app.switched",
    "app.error",
    "app.action",
    "display.connected",
    "display.disconnected",
    "settings.changed",
    "auth",
    "display.panel",
    "automation",
    "device.pairing",
]
Level = Literal["info", "warning", "error"]

HISTORY = 200
SUBSCRIBER_BUFFER = 64
COALESCE_WINDOW = timedelta(seconds=10)


class Event(BaseModel):
    id: int
    at: datetime
    kind: EventKind
    level: Level
    message: str
    app: str | None = None
    repeats: int = 1
    """How many identical events this entry stands for (see ``EventLog.emit``)."""


class EventLog:
    """Keeps the last ``HISTORY`` events in memory only (never on disk).

    Identical consecutive events within ``COALESCE_WINDOW`` (dragging a slider,
    a reconnecting tablet) update the newest entry in place, keeping its id, so
    a burst costs one slot. Subscribers get every new or updated entry; a
    subscriber that falls ``SUBSCRIBER_BUFFER`` events behind loses the oldest.
    """

    def __init__(self, now: Callable[[], datetime]) -> None:
        self._now = now
        self._events: deque[Event] = deque(maxlen=HISTORY)
        self._ids = itertools.count(1)
        self._subscribers: set[asyncio.Queue[Event]] = set()

    def recent(self) -> list[Event]:
        """Newest first."""
        return list(reversed(self._events))

    def emit(
        self, kind: EventKind, message: str, *, level: Level = "info", app: str | None = None
    ) -> Event:
        now = self._now()
        last = self._events[-1] if self._events else None
        if (
            last is not None
            and (last.kind, last.message, last.app, last.level) == (kind, message, app, level)
            and now - last.at <= COALESCE_WINDOW
        ):
            event = last.model_copy(update={"at": now, "repeats": last.repeats + 1})
            self._events[-1] = event
        else:
            event = Event(
                id=next(self._ids), at=now, kind=kind, level=level, message=message, app=app
            )
            self._events.append(event)
        for queue in self._subscribers:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(event)
        return event

    def subscribe(self) -> asyncio.Queue[Event]:
        queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=SUBSCRIBER_BUFFER)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[Event]) -> None:
        self._subscribers.discard(queue)
