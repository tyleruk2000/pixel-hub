"""The MQTT state bridge against the bundled broker: state topics and the last will,
commands (off by default, validated, rate limited, retained ones ignored), and Home
Assistant discovery checked against the documented schema."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Coroutine
from typing import Any

import pytest

from pixelhub.integrations.mqtt.bridge import (
    COMMAND_BURST,
    DisplayInfo,
    DisplayPort,
    StateBridge,
    discovery_payload,
    discovery_topic,
)
from pixelhub.integrations.mqtt.client import MqttClient
from pixelhub.integrations.mqtt.topics import Message
from pixelhub.integrations.settings import MqttSettings
from pixelhub.sdk.events import AppEvent
from tests.integrations.mqtt_helpers import endpoint, eventually, free_port, now, start_broker

ON = {"enabled": True, "host": "127.0.0.1", "publish_state": True}


class Display:
    def __init__(self) -> None:
        self.info = DisplayInfo("clock", 80, ("clock", "weather", "tiles"))
        self.shown: list[str] = []
        self.brightness: list[int] = []
        self.events: list[AppEvent] = []
        self.tasks: list[asyncio.Task[None]] = []

    async def show(self, app: str) -> None:
        self.shown.append(app)

    async def set_brightness(self, value: int) -> None:
        self.brightness.append(value)

    def raise_event(self, event: AppEvent) -> str:
        self.events.append(event)
        return "shown"

    def spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        self.tasks.append(asyncio.create_task(coro))

    def port(self) -> DisplayPort:
        return DisplayPort(
            info=lambda: self.info,
            show=self.show,
            set_brightness=self.set_brightness,
            raise_event=self.raise_event,
            spawn=self.spawn,
        )


async def setup(
    **settings: Any,
) -> tuple[Any, MqttClient, MqttClient, StateBridge, Display, list[Message]]:  # noqa: ANN401
    port = free_port()
    broker = await start_broker(port)
    client = MqttClient(now=now)
    observer = MqttClient(now=now)
    bridge = StateBridge(client, "abc123")
    display = Display()
    seen: list[Message] = []
    await observer.configure(endpoint(port, client_id="observer"))
    await eventually(lambda: observer.connected)
    observer.watch("#", seen.append)
    await asyncio.sleep(0.2)
    bridge.configure(MqttSettings.model_validate({**ON, **settings}), display.port())
    await client.configure(endpoint(port, will=("pixelhub/main/status", b"offline")))
    await eventually(lambda: client.connected)
    return broker, client, observer, bridge, display, seen


async def teardown(broker: Any, *clients: MqttClient) -> None:  # noqa: ANN401
    for client in clients:
        await client.stop()
    await broker.stop()


def values(seen: list[Message], topic: str) -> list[Any]:
    return [m.value for m in seen if m.topic == topic]


async def test_state_is_published_and_commands_are_off_by_default() -> None:
    assert MqttSettings().accept_commands is False
    broker, client, observer, bridge, display, seen = await setup()
    try:
        await eventually(lambda: values(seen, "pixelhub/main/app") == ["clock"])
        assert values(seen, "pixelhub/main/status") == ["online"]
        assert values(seen, "pixelhub/main/brightness") == [80]
        display.info = DisplayInfo("weather", 80, display.info.apps)
        bridge.display_changed()
        bridge.display_changed()  # unchanged: nothing more
        await eventually(lambda: values(seen, "pixelhub/main/app") == ["clock", "weather"])
        observer.publish("pixelhub/main/set/app", "tiles")
        await asyncio.sleep(0.3)
        assert display.shown == []  # commands are off
        bridge.event_raised(AppEvent(source="api", kind="x", title="Hi"), "shown")
        await asyncio.sleep(0.2)
        assert values(seen, "pixelhub/main/event") == []  # publish_events is off
        await client.stop(final=("pixelhub/main/status", b"offline"))
        await eventually(lambda: values(seen, "pixelhub/main/status") == ["online", "offline"])
    finally:
        await teardown(broker, client, observer)


async def test_commands_are_validated_and_rate_limited() -> None:
    broker, client, observer, bridge, display, seen = await setup(
        accept_commands=True, publish_events=True
    )
    try:
        await asyncio.sleep(0.3)
        observer.publish("pixelhub/main/set/app", "tiles")
        observer.publish("pixelhub/main/set/app", "not-installed")
        observer.publish("pixelhub/main/set/brightness", "40")
        observer.publish("pixelhub/main/set/brightness", "140")
        await eventually(lambda: display.shown == ["tiles"] and len(display.tasks) == 2)
        await asyncio.gather(*display.tasks)
        assert display.brightness == [40]
        assert bridge.rejected == 2
        await asyncio.sleep(3)  # let the bucket refill
        observer.publish(
            "pixelhub/main/set/event",
            json.dumps({"kind": "door", "title": "Door open", "priority": "high"}),
        )
        observer.publish("pixelhub/main/set/event", json.dumps({"kind": "Bad Kind!", "title": "x"}))
        observer.publish("pixelhub/main/notify", "Dinner is ready")
        await eventually(lambda: len(display.events) == 2)
        door, notify = display.events
        assert (door.source, door.kind, door.priority) == ("mqtt", "door", 75)
        assert (notify.kind, notify.title) == ("notify", "Dinner is ready")
        bridge.event_raised(door, "shown")
        await eventually(lambda: bool(values(seen, "pixelhub/main/event")))
        assert values(seen, "pixelhub/main/event")[0]["outcome"] == "shown"
        await asyncio.sleep(3)
        before = len(display.events)
        for i in range(COMMAND_BURST + 5):
            observer.publish("pixelhub/main/notify", f"spam {i}")
        await asyncio.sleep(0.5)
        assert len(display.events) - before <= COMMAND_BURST + 1
        # A retained command is ignored: it would replay on every reconnect.
        observer.publish("pixelhub/main/set/app", "weather", retain=True)
        await asyncio.sleep(0.3)
        assert display.shown == ["tiles"]
        observer.publish("pixelhub/main/set/app", b"", retain=True)  # clear it
    finally:
        await teardown(broker, client, observer)


REQUIRED_PLATFORM_KEYS = {
    "select": {"command_topic", "options"},
    "number": {"command_topic"},
    "notify": set(),
    "sensor": {"state_topic"},
}


def check_discovery_schema(payload: dict[str, Any]) -> None:
    """The device-based discovery rules from home-assistant.io/integrations/mqtt."""
    assert set(payload) <= {
        "device",
        "origin",
        "availability",
        "components",
        "qos",
        "state_topic",
        "command_topic",
        "encoding",
    }
    assert payload["device"]["identifiers"]
    assert payload["origin"]["name"]
    assert all("topic" in item for item in payload["availability"])
    assert payload["components"]
    unique_ids = set()
    for component_id, component in payload["components"].items():
        assert component_id.replace("_", "").isalnum()
        platform = component["platform"]
        assert REQUIRED_PLATFORM_KEYS[platform] <= set(component), component
        assert component["unique_id"] not in unique_ids
        unique_ids.add(component["unique_id"])
        if platform == "number":
            assert component["min"] < component["max"]
            assert component["step"] >= 0.001
            assert component["mode"] in ("auto", "box", "slider")


def test_discovery_payload_matches_the_documented_schema() -> None:
    info = DisplayInfo("clock", 50, ("clock", "tiles"))
    controls = discovery_payload(
        MqttSettings.model_validate({**ON, "accept_commands": True, "ha_discovery": True}),
        "abc123",
        info,
    )
    check_discovery_schema(controls)
    assert {c["platform"] for c in controls["components"].values()} == {
        "select",
        "number",
        "notify",
    }
    assert controls["components"]["app"]["options"] == ["clock", "tiles"]
    read_only = discovery_payload(
        MqttSettings.model_validate({**ON, "ha_discovery": True}), "abc123", info
    )
    check_discovery_schema(read_only)
    assert {c["platform"] for c in read_only["components"].values()} == {"sensor"}
    assert (
        discovery_topic(MqttSettings.model_validate(ON))
        == "homeassistant/device/pixelhub_main/config"
    )


async def test_discovery_is_published_republished_and_removed() -> None:
    broker, client, observer, bridge, display, seen = await setup(
        ha_discovery=True, accept_commands=True
    )
    topic = "homeassistant/device/pixelhub_main/config"
    try:
        await eventually(lambda: len(values(seen, topic)) == 1)
        check_discovery_schema(values(seen, topic)[0])
        observer.publish("homeassistant/status", "online")  # Home Assistant restarted
        await eventually(lambda: len(values(seen, topic)) == 2)
        bridge.configure(MqttSettings.model_validate(ON), display.port())
        await eventually(lambda: values(seen, topic)[-1] == "")  # removed
    finally:
        await teardown(broker, client, observer)
    with pytest.raises(ValueError, match="state publishing"):
        MqttSettings.model_validate({"ha_discovery": True})
