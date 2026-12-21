"""Every message on an MQTT topic filter, for apps that need a stream rather than the
latest value (``ctx.subscribe_source(MqttRef(topic))`` gives the latest value of one
exact topic; this gives each message on a wildcard filter).

```python
manifest = AppManifest(..., required_providers=("mqtt",))

async def start(self, ctx: AppContext) -> None:
    self.watch = ctx.watch_topics("msh/EU_868/2/json/#", self.on_message)
```

PixelHub shares one subscription per filter between every app and closes an app's
watches when it stops. Messages arrive on the event loop. A watch without a callback
keeps up to ``maxsize`` messages for ``async for message in watch`` and drops the oldest
when full (``watch.dropped`` counts them). With ``raw=True`` messages carry the payload
bytes too (binary protocols); ``value`` is always the decoded JSON or text. While the
``mqtt`` provider is simulated (Settings -> Data sources) nothing is delivered and
``link.simulated`` is true.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from pydantic import JsonValue

MQTT_PROVIDER = "mqtt"
DEFAULT_QUEUE = 256
MAX_QUEUE = 10_000


@dataclass(frozen=True, slots=True)
class TopicMessage:
    topic: str
    value: JsonValue
    """The payload as JSON if it parses, else UTF-8 text."""
    payload: bytes | None
    """The payload bytes, for watches made with ``raw=True``; else None."""
    retained: bool
    received_at: datetime


class Closable(Protocol):
    def close(self) -> None: ...


class TopicLink(Protocol):
    """PixelHub's shared MQTT connection, as apps see it (``ctx.topic_link()``)."""

    @property
    def connected(self) -> bool: ...

    @property
    def simulated(self) -> bool:
        """The ``mqtt`` provider is in simulation mode: nothing is delivered."""
        ...

    @property
    def last_error(self) -> str | None: ...

    async def changed(self) -> None:
        """Wait until the connection state (or simulation mode) changes."""
        ...

    def watch(
        self, topic_filter: str, callback: Callable[[TopicMessage], None], *, raw: bool = False
    ) -> Closable:
        """Low level: ``callback`` for every matching message until ``close()``."""
        ...


class TopicWatch:
    """One watch on a topic filter (``ctx.watch_topics``)."""

    def __init__(
        self,
        topic_filter: str,
        on_message: Callable[[TopicMessage], None] | None = None,
        *,
        maxsize: int = DEFAULT_QUEUE,
    ) -> None:
        if not 1 <= maxsize <= MAX_QUEUE:
            raise ValueError(f"maxsize must be 1..{MAX_QUEUE}")
        self.topic_filter = topic_filter
        self._on_message = on_message
        self._queue: deque[TopicMessage] = deque(maxlen=maxsize)
        self._ready = asyncio.Event()
        self._handle: Closable | None = None
        self.closed = False
        self.dropped = 0
        """Messages dropped because the queue was full (oldest first)."""

    def attach(self, handle: Closable) -> None:
        """For PixelHub: the link's subscription behind this watch."""
        self._handle = handle

    def deliver(self, message: TopicMessage) -> None:
        """For PixelHub: one message from the link."""
        if self.closed:
            return
        if self._on_message is not None:
            self._on_message(message)
            return
        if len(self._queue) == self._queue.maxlen:
            self.dropped += 1
        self._queue.append(message)
        self._ready.set()

    def close(self) -> None:
        """Stop watching (idempotent); a waiting ``async for`` ends."""
        if self.closed:
            return
        self.closed = True
        if self._handle is not None:
            self._handle.close()
        self._ready.set()

    def __aiter__(self) -> AsyncIterator[TopicMessage]:
        return self._messages()

    async def _messages(self) -> AsyncIterator[TopicMessage]:
        if self._on_message is not None:
            raise RuntimeError("this watch delivers to its callback, not to async for")
        while True:
            while self._queue:
                yield self._queue.popleft()
            if self.closed:
                return
            self._ready.clear()
            await self._ready.wait()
