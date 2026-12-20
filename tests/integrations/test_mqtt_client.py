"""The MQTT client against the bundled broker (amqtt) on localhost: auth, shared
subscriptions, the latest-value cache, last will, reconnect with backoff, probing."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from pixelhub.integrations.mqtt.broker import BundledBroker
from pixelhub.integrations.mqtt.client import LinkState, MqttClient, probe
from pixelhub.integrations.mqtt.provider import MqttTopic
from pixelhub.integrations.mqtt.topics import Message, decode, matches
from pixelhub.integrations.settings import BrokerSettings
from pixelhub.providers import ProviderManager, ProviderState
from tests.integrations.mqtt_helpers import (
    PASSWORD,
    endpoint,
    eventually,
    free_port,
    now,
    start_broker,
)


def peer(port: int, client_id: str = "peer", **will: object) -> mqtt.Client:
    client = mqtt.Client(CallbackAPIVersion.VERSION2, client_id=client_id)
    client.username_pw_set("pixelhub", PASSWORD)
    if will:
        client.will_set(**will)  # type: ignore[arg-type]
    client.connect("127.0.0.1", port, 10)
    client.loop_start()
    return client


def stop_peer(client: mqtt.Client) -> None:
    client.disconnect()
    client.loop_stop()


def test_topic_matching_and_decoding() -> None:
    assert matches("a/+/c", "a/b/c")
    assert matches("a/#", "a/b/c")
    assert matches("a/#", "a")
    assert not matches("a/+", "a/b/c")
    assert not matches("#", "$SYS/broker")
    assert matches("$SYS/#", "$SYS/broker")
    assert decode(b'{"value": 12.5}') == {"value": 12.5}
    assert decode(b"21.5") == 21.5
    assert decode(b"ON") == "ON"
    assert decode(b"{broken") == "{broken"
    assert decode(b"\xff\xfe") == "��"


async def test_subscribe_publish_cache_and_refcount() -> None:
    port = free_port()
    broker = await start_broker(port)
    client = MqttClient(now=now)
    seen_a: list[Message] = []
    seen_b: list[Message] = []
    try:
        await client.configure(endpoint(port))
        await eventually(lambda: client.connected)
        a = client.watch("home/+/temp", seen_a.append)
        b = client.watch("home/+/temp", seen_b.append)
        assert client.status().subscriptions == 1
        sender = peer(port)
        await asyncio.sleep(0.2)
        sender.publish("home/kitchen/temp", b"21.5").wait_for_publish(2)
        sender.publish("home/kitchen/humidity", b"40").wait_for_publish(2)
        await eventually(lambda: len(seen_a) == 1 and len(seen_b) == 1)
        assert seen_a[0].value == 21.5
        assert seen_a[0].topic == "home/kitchen/temp"
        a.close()
        sender.publish("home/hall/temp", b"19").wait_for_publish(2)
        await eventually(lambda: len(seen_b) == 2)
        assert len(seen_a) == 1
        b.close()
        assert client.status().subscriptions == 0
        # The cache replays an exact topic's latest value to a new watcher.
        replayed: list[Message] = []
        client.watch("home/hall/temp", replayed.append).close()
        assert [m.value for m in replayed] == [19]
        assert [m.topic for m in client.recent("home/#")] == ["home/hall/temp", "home/kitchen/temp"]
        assert broker.status().clients == 2
        stop_peer(sender)
    finally:
        await client.stop()
        await broker.stop()


async def test_wrong_password_and_anonymous_are_refused() -> None:
    port = free_port()
    broker = await start_broker(port)
    try:
        bad = await probe(endpoint(port, password="nope"))
        assert not bad.ok
        assert "refused" in bad.message
        anonymous = await probe(endpoint(port, username="", password=None))
        assert not anonymous.ok
        good = await probe(endpoint(port))
        assert good.ok, good.message
        assert good.message == f"connected to 127.0.0.1:{port}"
    finally:
        await broker.stop()
    closed = await probe(endpoint(port), timeout=3)
    assert not closed.ok
    assert "refused" in closed.message


async def test_anonymous_only_when_allowed_on_localhost() -> None:
    port = free_port()
    broker = await start_broker(port, allow_anonymous=True)
    try:
        assert (await probe(endpoint(port, username="", password=None))).ok
    finally:
        await broker.stop()


async def test_reconnects_with_backoff_and_resubscribes() -> None:
    port = free_port()
    broker = await start_broker(port)
    delays: list[float] = []

    async def sleep(seconds: float) -> None:
        delays.append(seconds)
        await asyncio.sleep(0.05)

    client = MqttClient(now=now, sleep=sleep, rng=lambda: 1.0)
    seen: list[Message] = []
    try:
        await client.configure(endpoint(port))
        await eventually(lambda: client.connected)
        client.watch("x/y", seen.append)
        await broker.stop()
        await eventually(lambda: client.status().state is LinkState.ERROR)
        assert client.status().last_error is not None
        await eventually(lambda: len(delays) >= 3)
        assert delays[:3] == [1.0, 2.0, 4.0]  # doubling, no jitter with rng=1.0
        broker = await start_broker(port)
        await eventually(lambda: client.connected, timeout=8)
        assert client.status().failures == 0
        sender = peer(port)
        await asyncio.sleep(0.2)
        sender.publish("x/y", b'{"value": 1}').wait_for_publish(2)
        await eventually(lambda: bool(seen))
        assert seen[-1].value == {"value": 1}
        stop_peer(sender)
    finally:
        await client.stop()
        await broker.stop()


async def test_last_will_and_clean_offline_message() -> None:
    port = free_port()
    broker = await start_broker(port)
    client = MqttClient(now=now)
    watcher = MqttClient(now=now)
    seen: list[Message] = []
    try:
        await watcher.configure(endpoint(port, client_id="watcher"))
        await eventually(lambda: watcher.connected)
        watcher.watch("pixelhub/main/status", seen.append)
        await client.configure(endpoint(port, will=("pixelhub/main/status", b"offline")))
        await eventually(lambda: client.connected)
        assert client.publish("pixelhub/main/status", b"online", retain=True)
        await eventually(lambda: [m.value for m in seen] == ["online"])
        await client.stop(final=("pixelhub/main/status", b"offline"))
        await eventually(lambda: [m.value for m in seen] == ["online", "offline"])
        # An unclean exit: the broker publishes the will itself.
        lost = peer(port, "lost", topic="pixelhub/lost/status", payload=b"offline", retain=True)
        watcher.watch("pixelhub/lost/status", seen.append)
        await asyncio.sleep(0.2)
        sock = lost.socket()
        assert sock is not None
        sock.close()
        await eventually(lambda: seen[-1].topic == "pixelhub/lost/status", timeout=8)
        assert seen[-1].value == "offline"
        lost.loop_stop()
    finally:
        await watcher.stop()
        await client.stop()
        await broker.stop()


async def test_topic_provider_freshness_and_broker_outage() -> None:
    port = free_port()
    broker = await start_broker(port)
    client = MqttClient(now=now, sleep=lambda _s: asyncio.sleep(0.05))
    manager = ProviderManager()
    manager.start()
    try:
        await client.configure(endpoint(port))
        await eventually(lambda: client.connected)
        sub = manager.subscribe(MqttTopic(client, "sensors/out", timedelta(minutes=5)))
        await asyncio.sleep(0.1)
        assert sub.status().state is ProviderState.PENDING
        sender = peer(port)
        await asyncio.sleep(0.2)
        sender.publish("sensors/out", b"7.5", retain=True).wait_for_publish(2)
        await eventually(lambda: sub.snapshot is not None)
        assert sub.snapshot is not None
        assert sub.snapshot.value == 7.5
        assert sub.snapshot.source == "mqtt"
        stop_peer(sender)
        await broker.stop()
        await eventually(lambda: sub.status().state is ProviderState.ERROR)
        assert sub.snapshot.value == 7.5  # last known good, never replaced by a guess
        sub.close()
    finally:
        await manager.aclose()
        await client.stop()
        await broker.stop()


async def test_broker_refuses_to_start_on_a_busy_port_and_reports_it() -> None:
    port = free_port()
    first = await start_broker(port)
    second = BundledBroker(lambda: PASSWORD)
    try:
        await second.apply(BrokerSettings(enabled=True, port=port))
        assert not second.running
        assert second.status().last_error is not None
    finally:
        await second.stop()
        await first.stop()
    missing = BundledBroker(lambda: None)
    await missing.apply(BrokerSettings(enabled=True, port=port))
    assert missing.status().last_error == "no broker password is stored"


async def test_broker_topics_are_stable_during_retained_replay() -> None:
    broker = await start_broker(free_port())
    try:
        topics = broker._broker._subscriptions
        topics["main/status"] = []
        topics["display/status"] = []
        replay = iter(topics)
        assert next(replay) == "main/status"
        # While amqtt awaits retained delivery, another connection subscribes.
        topics["new/status"] = []
        assert list(replay) == ["display/status"]
        assert "new/status" in list(topics)
    finally:
        await broker.stop()
