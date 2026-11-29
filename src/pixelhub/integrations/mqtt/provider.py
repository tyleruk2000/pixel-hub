"""``MqttTopic``: one topic's latest value as a push provider (shared, refcounted)."""

from __future__ import annotations

from collections.abc import Hashable
from datetime import timedelta
from typing import TYPE_CHECKING

from pixelhub.integrations.simulated import SimulatedNumber
from pixelhub.providers import PushProvider, PushSink
from pixelhub.sdk.sources import MQTT

if TYPE_CHECKING:
    from pydantic import JsonValue

    from pixelhub.integrations.mqtt.client import MqttClient


class MqttTopic(PushProvider["JsonValue"]):
    """The newest payload on ``topic`` (decoded JSON, else text), stamped when received.

    While the broker is unreachable the status is an error and the last value is
    kept until it goes stale; it is never replaced by a guess.
    """

    id = MQTT
    source = "mqtt"
    refresh_interval = timedelta(seconds=5)
    """Only the simulated sampling period: live values arrive when published."""

    def __init__(self, client: MqttClient, topic: str, stale_after: timedelta) -> None:
        self.client = client
        self.topic = topic
        self.stale_after = stale_after

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.topic, int(self.stale_after.total_seconds()))

    async def listen(self, sink: PushSink[JsonValue]) -> None:
        with self.client.watch(self.topic, lambda m: sink.value(m.value, m.received_at)):
            while True:
                if self.client.connected:
                    sink.ok()
                else:
                    sink.fail(self.client.status().last_error or "not connected to the broker")
                await self.client.changed()

    def simulated(self) -> SimulatedNumber:
        return SimulatedNumber(self.topic)
