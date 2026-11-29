"""Mesh networks over the owner's MQTT broker: every message on a topic filter, folded
into a ``MeshLog``.

PixelHub's MQTT client (``pixelhub.integrations.mqtt``) keeps only the newest
value per topic for tiles; mesh gateways publish a stream of packets on many
topics (``msh/EU_868/2/json/LongFast/!a1b2c3d4``), so these providers watch a
wildcard filter on the same shared connection and keep their own bounded
picture. The client is passed in as an ``MqttBus`` (structural type), so this
module does not depend on the integration package.
"""

from __future__ import annotations

import asyncio
import contextlib
from abc import abstractmethod
from collections.abc import Callable, Hashable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Protocol

from pixelhub.providers.mesh import MeshLog, MeshState
from pixelhub.providers.push import PushProvider

if TYPE_CHECKING:
    from pydantic import JsonValue

    from pixelhub.providers.push import PushSink

PUBLISH_EVERY = 1.0
"""At most one new snapshot a second while packets stream in."""
RESTAMP_EVERY = 60.0
"""While the broker link is up the picture is current: re-stamp it this often."""


class MqttMessage(Protocol):
    @property
    def topic(self) -> str: ...
    @property
    def value(self) -> JsonValue: ...
    @property
    def received_at(self) -> datetime: ...


class _Closable(Protocol):
    def close(self) -> None: ...


class _LinkStatus(Protocol):
    @property
    def last_error(self) -> str | None: ...


class MqttBus(Protocol):
    """What these providers need from PixelHub's MQTT client."""

    @property
    def connected(self) -> bool: ...
    def watch(
        self, topic_filter: str, callback: Callable[[MqttMessage], None], *, replay: bool = True
    ) -> _Closable: ...
    async def changed(self) -> None: ...
    def status(self) -> _LinkStatus: ...


def _utcnow() -> datetime:
    return datetime.now(UTC)


class MeshMqttFeed(PushProvider[MeshState]):
    """Base class: subclasses set ``id``/``source`` and implement ``handle``."""

    refresh_interval = timedelta(seconds=10)
    """Only the simulated sampling period."""
    stale_after = timedelta(minutes=10)

    def __init__(
        self,
        bus: MqttBus | None,
        filters: tuple[str, ...],
        *,
        latitude: float | None = None,
        longitude: float | None = None,
        now: Callable[[], datetime] = _utcnow,
    ) -> None:
        self.bus = bus
        self.filters = filters
        self.latitude = latitude
        self.longitude = longitude
        self._now = now
        self.log = MeshLog()
        """Kept across broker reconnects."""
        self._wake = asyncio.Event()
        self._dirty = False

    @property
    def params(self) -> tuple[Hashable, ...]:
        return self.filters

    @abstractmethod
    def handle(self, topic: str, value: JsonValue, at: datetime) -> bool:
        """Fold one MQTT message into ``self.log``; True if it changed anything."""

    def _received(self, message: MqttMessage) -> None:
        try:
            changed = self.handle(message.topic, message.value, message.received_at)
        except (ValueError, TypeError, KeyError):
            return  # a malformed message is ignored, never guessed at
        if changed:
            self._dirty = True
            self._wake.set()

    async def listen(self, sink: PushSink[MeshState]) -> None:
        bus = self.bus
        if bus is None:
            raise ConnectionError("MQTT is not set up (Settings → MQTT)")
        watches = [bus.watch(f, self._received, replay=False) for f in self.filters]
        last: datetime | None = None
        try:
            while True:
                if bus.connected:
                    now = self._now()
                    due = last is None or (now - last).total_seconds() >= RESTAMP_EVERY
                    if self._dirty or due:
                        sink.value(self.log.state(now), now)
                        self._dirty = False
                        last = now
                else:
                    sink.fail(bus.status().last_error or "not connected to the MQTT broker")
                wake = asyncio.ensure_future(self._wake.wait())
                link = asyncio.ensure_future(bus.changed())
                try:
                    await asyncio.wait(
                        {wake, link}, timeout=RESTAMP_EVERY, return_when="FIRST_COMPLETED"
                    )
                finally:
                    for task in (wake, link):
                        task.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await task
                self._wake.clear()
                await asyncio.sleep(PUBLISH_EVERY)  # gather a burst into one snapshot
        finally:
            for watch in watches:
                watch.close()
