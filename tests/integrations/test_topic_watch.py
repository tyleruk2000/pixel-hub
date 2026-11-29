"""``ctx.watch_topics``: every message on a wildcard filter through the shared client
(one broker subscription however many apps watch), raw bytes on request, a bounded
queue that drops the oldest, simulation mode, the manifest check, and automatic
closing when the app stops."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import paho.mqtt.client as mqtt
import pytest
from paho.mqtt.enums import CallbackAPIVersion

from pixelhub.engine import AppServices, Engine
from pixelhub.integrations.mqtt.client import MqttClient
from pixelhub.integrations.mqtt.link import AppTopicLink
from pixelhub.registry import AppRegistry, InstalledApp
from pixelhub.sdk import AppContext, AppPlugin, NoConfig, Preferences, TopicMessage, TopicWatch
from tests.fakes import FakeClock, manifest
from tests.integrations.mqtt_helpers import (
    PASSWORD,
    endpoint,
    eventually,
    free_port,
    now,
    start_broker,
)

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


def publisher(port: int) -> mqtt.Client:
    client = mqtt.Client(CallbackAPIVersion.VERSION2, client_id="sender")
    client.username_pw_set("pixelhub", PASSWORD)
    client.connect("127.0.0.1", port, 10)
    client.loop_start()
    return client


def context(link: Any, required: tuple[str, ...] = ("mqtt",)) -> AppContext:
    return AppContext(
        NOW, Preferences(), lambda: None, required_providers=required, _topic_link=lambda: link
    )


async def test_watch_topics_shares_subscriptions_and_delivers_raw_bytes() -> None:
    port = free_port()
    broker = await start_broker(port)
    client = MqttClient(now=now)
    simulated = False
    link = AppTopicLink(client, lambda: simulated)
    try:
        await client.configure(endpoint(port))
        await eventually(lambda: client.connected)
        seen: list[TopicMessage] = []
        first = context(link).watch_topics("msh/+/2/#", seen.append, raw=True)
        queued = context(link).watch_topics("msh/+/2/#")
        assert client.status().subscriptions == 1  # shared by both apps
        assert link.connected
        sender = publisher(port)
        await asyncio.sleep(0.2)
        sender.publish("msh/EU_868/2/e/LongFast/!a1", b"\x08\x96\x01\xff").wait_for_publish(2)
        sender.publish("msh/EU_868/2/json/LongFast/!a1", b'{"from": 1}').wait_for_publish(2)
        sender.publish("other/topic", b"x").wait_for_publish(2)
        await eventually(lambda: len(seen) == 2)
        assert seen[0].payload == b"\x08\x96\x01\xff"  # binary survives
        assert seen[1].value == {"from": 1}
        received = []
        async with asyncio.timeout(2):
            async for message in queued:
                received.append(message)
                if len(received) == 2:
                    break
        assert [m.payload for m in received] == [None, None]  # raw only on request
        first.close()
        queued.close()
        assert client.status().subscriptions == 0

        simulated = True
        quiet: list[TopicMessage] = []
        watch = context(link).watch_topics("msh/#", quiet.append)
        sender.publish("msh/x", b"1").wait_for_publish(2)
        await asyncio.sleep(0.3)
        assert quiet == []
        assert not link.connected
        assert link.last_error is not None
        assert "simulated" in link.last_error
        watch.close()
        sender.disconnect()
        sender.loop_stop()
    finally:
        await client.stop()
        await broker.stop()


def test_the_manifest_must_declare_mqtt_and_filters_are_checked() -> None:
    link = AppTopicLink(MqttClient(now=now), lambda: False)
    with pytest.raises(ValueError, match="required_providers"):
        context(link, required=()).watch_topics("a/#")
    with pytest.raises(ValueError, match="last level"):
        context(link).watch_topics("a/#/b")
    with pytest.raises(RuntimeError, match="no MQTT"):
        context(None).watch_topics("a/#")


def message(i: int) -> TopicMessage:
    return TopicMessage(f"t/{i}", i, None, retained=False, received_at=NOW)


async def test_the_queue_drops_the_oldest_and_close_ends_iteration() -> None:
    watch = TopicWatch("t/#", maxsize=2)
    for i in range(5):
        watch.deliver(message(i))
    assert watch.dropped == 3

    async def drain() -> list[int]:
        return [m.value async for m in watch]  # type: ignore[misc]

    task = asyncio.create_task(drain())
    await asyncio.sleep(0.01)
    watch.close()
    assert await task == [3, 4]
    with pytest.raises(ValueError, match="maxsize"):
        TopicWatch("t/#", maxsize=0)


class Watcher(AppPlugin[NoConfig]):
    manifest = manifest("watcher", required_providers=("mqtt",))
    watch: TopicWatch | None = None

    async def start(self, ctx: AppContext) -> None:
        type(self).watch = ctx.watch_topics("a/#", lambda _m: None)

    def render(self, canvas: Any, ctx: Any) -> None:
        del canvas, ctx


async def test_watches_close_when_the_app_stops() -> None:
    client = MqttClient(now=now)
    link = AppTopicLink(client, lambda: False)
    plugin = Watcher(NoConfig())
    registry = AppRegistry({"watcher": InstalledApp(plugin, "builtin")})
    engine = Engine(registry, clock=FakeClock(), services=AppServices(topics=lambda: link))
    await engine.keep_running(["watcher"])
    assert client.status().subscriptions == 1
    await engine.keep_running([])
    assert Watcher.watch is not None
    assert Watcher.watch.closed
    assert client.status().subscriptions == 0
    await engine.shutdown()
