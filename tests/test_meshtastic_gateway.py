"""Exercise the proposed external gateway's public JSON contract, without a radio."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from pixelhub.apps.meshtastic import MeshtasticConfig
from pixelhub.providers.meshtastic import MeshtasticMqtt, topic_filters


def test_documented_gateway_payload_works_with_the_unmodified_consumer() -> None:
    page = Path(__file__).parents[1] / "docs" / "meshtastic-gateway.md"
    payload = json.loads(
        page.read_text(encoding="utf-8").split("```json\n", 1)[1].split("```", 1)[0]
    )
    config = MeshtasticConfig(
        root_topic="owned/radio", channels=["Workshop"], show_channel_text=False
    )
    filters = topic_filters(config.root_topic, tuple(config.channels))
    assert filters == ("owned/radio/2/json/Workshop/+",)
    assert not config.show_channel_text
    assert not config.show_direct_text
    feed = MeshtasticMqtt(None, filters)
    now = datetime(2026, 12, 18, 19, 0, tzinfo=UTC)
    topic = "owned/radio/2/json/Workshop/!00000002"
    assert feed.handle(topic, payload, now)
    assert not feed.handle(topic, payload, now)
    assert not feed.handle(topic.replace("/json/", "/e/"), payload, now)
    assert not feed.handle(topic, "binary data", now)
    state = feed.log.state(now)
    assert state.packets == 1
    assert not state.messages
    assert len(state.nodes) == 1
    node = state.nodes[0]
    assert node.id == "!00000001"
    assert node.battery == 79
    assert node.voltage == 4.05
    assert node.gateway == "!00000002"
    assert node.last_heard == now
    assert node.latitude is None
    assert node.longitude is None
    assert node.long_name is None
    assert node.short_name is None
