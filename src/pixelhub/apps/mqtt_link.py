"""Reach PixelHub's shared MQTT connection from a mesh app.

The SDK offers ``ctx.subscribe_source(MqttRef(topic))`` for one exact topic's
latest value, which is what dashboard tiles need. Mesh gateways publish a stream
of packets across many topics, so the mesh apps need every message on a
wildcard filter. Until the SDK has a public call for that, this helper asks the
context to resolve an MQTT reference (no subscription is made) and takes the
shared client from the provider it gets back. Built-in apps only; see
docs/radio.md ("Platform gap").
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pixelhub.integrations.mqtt.client import MqttClient
from pixelhub.integrations.mqtt.provider import MqttTopic
from pixelhub.sdk.sources import MqttRef

if TYPE_CHECKING:
    from pixelhub.providers.mqtt_stream import MqttBus
    from pixelhub.sdk import AppContext

_PROBE = MqttRef(topic="pixelhub/mesh-probe")


def mqtt_bus(ctx: AppContext) -> MqttBus | None:
    """The shared MQTT client, or None where there is none (tests, ``pixelhub render``)."""
    try:
        provider = ctx._resolve_source(_PROBE)  # private: see the module docstring
    except (RuntimeError, LookupError):
        return None
    if isinstance(provider, MqttTopic) and isinstance(provider.client, MqttClient):
        bus: MqttBus = provider.client
        return bus
    return None
