"""``ctx.topic_link()``: the shared MQTT connection as apps see it (``sdk.topics``).

Watches go through the client's own reference-counted subscriptions (one broker
subscription per filter, however many apps watch it). While the ``mqtt`` provider is
simulated nothing reaches apps and the link reports itself as simulated.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pixelhub.sdk.sources import check_topic
from pixelhub.sdk.topics import Closable, TopicMessage

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.integrations.mqtt.client import MqttClient
    from pixelhub.integrations.mqtt.topics import Message

SIMULATED = "MQTT is simulated (Settings > Data sources)"


class AppTopicLink:
    def __init__(self, client: MqttClient, simulated: Callable[[], bool]) -> None:
        self._client = client
        self._simulated = simulated

    @property
    def simulated(self) -> bool:
        return self._simulated()

    @property
    def connected(self) -> bool:
        return self._client.connected and not self.simulated

    @property
    def last_error(self) -> str | None:
        return SIMULATED if self.simulated else self._client.status().last_error

    async def changed(self) -> None:
        await self._client.changed()

    def watch(
        self, topic_filter: str, callback: Callable[[TopicMessage], None], *, raw: bool = False
    ) -> Closable:
        check_topic(topic_filter, wildcards=True)

        def forward(message: Message) -> None:
            if self._simulated():
                return
            payload = message.payload if raw else None
            callback(
                TopicMessage(
                    message.topic, message.value, payload, message.retained, message.received_at
                )
            )

        return self._client.watch(topic_filter, forward, replay=False)
