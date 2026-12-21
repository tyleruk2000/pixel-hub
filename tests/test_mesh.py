"""Meshtastic and MeshCore: the MQTT JSON handlers (documented-shape fixtures and packets
built from MeshCore's published format), the stream provider on a fake broker, privacy,
events and every screen.

Neither fixture is a capture from a live mesh; see the fixture header and docs/radio.md.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import struct
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import JsonValue

from pixelhub.apps.mesh_app import MeshApp
from pixelhub.apps.meshcore import MeshCoreApp, MeshCoreConfig
from pixelhub.apps.meshtastic import MeshtasticApp, MeshtasticConfig
from pixelhub.providers.mesh import MeshLog, MeshState
from pixelhub.providers.meshcore import (
    MeshCoreMqtt,
    SimulatedMeshCore,
    decode_advert,
    decode_packet,
    encode_advert_packet,
    encode_group_text,
)
from pixelhub.providers.meshcore import topic_filters as meshcore_topics
from pixelhub.providers.meshtastic import MeshtasticMqtt, SimulatedMesh, node_id, topic_filters
from pixelhub.sdk import AppEvent, Location, Preferences, RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden
from tests.radio_helpers import assert_paper

if TYPE_CHECKING:
    from collections.abc import Callable

FIXTURES = Path(__file__).resolve().parent / "fixtures"
NOW = datetime(2026, 11, 29, 12, 0, 3, tzinfo=UTC)
HOME = Preferences(location=Location("Home", 51.5, -0.12))
SIZES = ((128, 64), (64, 32))


def documented() -> list[dict[str, Any]]:
    text = (FIXTURES / "meshtastic_json_documented_shape.jsonl").read_text(encoding="utf-8")
    rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    return [r for r in rows if "topic" in r]


def fixture_state() -> tuple[MeshtasticMqtt, MeshState]:
    feed = MeshtasticMqtt(None, topic_filters("msh/EU_868", ()))
    for i, row in enumerate(documented()):
        feed.handle(row["topic"], row["payload"], NOW - timedelta(minutes=30 - i))
    return feed, feed.log.state(NOW)


# -- Meshtastic JSON ----------------------------------------------------------------------


def test_topic_filters() -> None:
    assert topic_filters("msh/EU_868/", ()) == ("msh/EU_868/2/json/+/+",)
    assert topic_filters("msh/US", ("LongFast", "Club")) == (
        "msh/US/2/json/LongFast/+",
        "msh/US/2/json/Club/+",
    )
    assert node_id(-1) == "!ffffffff"  # firmware before 2.2.0 sent signed numbers


def test_documented_messages_build_nodes_and_messages() -> None:
    feed, state = fixture_state()
    hill = state.node("!bcbecdd8")
    assert hill is not None
    assert (hill.short_name, hill.long_name, hill.role) == ("HILL", "Hilltop router", "ROUTER")
    assert hill.latitude == pytest.approx(51.6123456)
    assert hill.longitude == pytest.approx(-0.1234567)
    assert (hill.battery, hill.voltage, hill.channel_util, hill.air_util_tx) == (
        101,
        4.2,
        12.5,
        1.25,
    )
    assert hill.powered
    assert (hill.snr, hill.rssi, hill.hops) == (6.0, -97, 0)
    far = state.node("!12345678")
    assert far is not None
    assert (far.temperature_c, far.humidity, far.pressure_hpa) == (6.5, 77.5, 1009.5)
    assert (far.battery, far.hops) == (15, 2)
    assert far.snr is None  # two hops out: the SNR belongs to the last relay
    base = state.node("!7efeee00")
    assert base is not None
    assert base.short_name == "BA0"
    channel, dm = sorted(state.messages, key=lambda m: m.seq)
    assert (channel.channel, channel.text, channel.direct) == (
        "LongFast",
        "Hello mesh from the hill",
        False,
    )
    assert (dm.channel, dm.direct, dm.to) == ("DM", True, "!7efeee00")
    assert len(state.messages) == 2  # the same packet via a second gateway counts once
    assert "!7efeee00" in state.gateways
    assert feed.handle("msh/EU_868/2/e/LongFast/!7efeee00", {"from": 1}, NOW) is False
    assert feed.handle("msh/EU_868/2/json/LongFast/!x", "not json", NOW) is False


def test_text_payload_that_is_json_is_kept_as_text() -> None:
    feed = MeshtasticMqtt(None, ())
    env = {"from": 1, "to": 4294967295, "id": 7, "type": "text", "payload": {"a": 1}}
    assert feed.envelope(env, "LongFast", "!00000001", NOW)
    [message] = feed.log.state(NOW).messages
    assert message.text == '{"a": 1}'


def test_log_bounds() -> None:
    log = MeshLog(max_nodes=3, max_messages=2)
    for i in range(5):
        log.node(f"!{i:08x}", NOW + timedelta(seconds=i))
        log.message(NOW, f"!{i:08x}", "LongFast", "hi", direct=False)
    state = log.state(NOW)
    assert [n.id for n in state.nodes] == ["!00000004", "!00000003", "!00000002"]
    assert len(state.messages) == 2
    assert state.per_hour[-1] == 5


@dataclass
class FakeMessage:
    topic: str
    value: Any
    received_at: datetime


@dataclass
class FakeBus:
    connected: bool = True
    watchers: dict[str, Callable[[Any], None]] = field(default_factory=dict)
    closed: list[str] = field(default_factory=list)
    _changed: asyncio.Event = field(default_factory=asyncio.Event)

    def watch(
        self, topic_filter: str, callback: Callable[[Any], None], *, raw: bool = False
    ) -> Any:
        assert raw is False
        self.watchers[topic_filter] = callback
        bus = self

        class Handle:
            def close(self) -> None:
                bus.closed.append(topic_filter)

        return Handle()

    async def changed(self) -> None:
        await self._changed.wait()

    @property
    def last_error(self) -> str | None:
        return "connection refused"


@dataclass
class Sink:
    values: list[MeshState] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def value(self, value: MeshState, at: datetime | None = None) -> None:
        del at
        self.values.append(value)

    def ok(self) -> None:
        return None

    def fail(self, error: str) -> None:
        self.errors.append(error)


async def test_stream_provider_on_a_fake_broker() -> None:
    bus = FakeBus()
    feed = MeshtasticMqtt(bus, ("msh/EU_868/2/json/+/+",))
    sink = Sink()
    task = asyncio.create_task(feed.listen(sink))
    await asyncio.sleep(0.05)
    assert list(bus.watchers) == ["msh/EU_868/2/json/+/+"]
    assert sink.values  # an (empty) picture as soon as the link is up
    for row in documented():
        bus.watchers["msh/EU_868/2/json/+/+"](FakeMessage(row["topic"], row["payload"], NOW))
    bus.watchers["msh/EU_868/2/json/+/+"](FakeMessage("msh/EU_868/2/json/x/!1", {"from": "x"}, NOW))
    await asyncio.sleep(1.2)
    assert len(sink.values[-1].nodes) == 3
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert bus.closed == ["msh/EU_868/2/json/+/+"]


async def test_stream_provider_reports_a_down_link_and_missing_mqtt() -> None:
    bus = FakeBus(connected=False)
    sink = Sink()
    task = asyncio.create_task(MeshtasticMqtt(bus, ("a/#",)).listen(sink))
    await asyncio.sleep(0.05)
    assert sink.errors == ["connection refused"]
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with pytest.raises(ConnectionError, match="MQTT is not set up"):
        await MeshtasticMqtt(None, ("a/#",)).listen(sink)


# -- MeshCore -----------------------------------------------------------------------------


def test_meshcore_packet_and_advert_decoding() -> None:
    raw = encode_advert_packet(0x42, name="Hill RPT", kind=2, position=(51.25, -0.5), hops=3)
    packet = decode_packet(raw)
    assert (packet.route, packet.kind, packet.version, packet.hops) == ("FLOOD", "ADVERT", 0, 3)
    assert packet.path == bytes([0x10, 0x11, 0x12])
    advert = decode_advert(packet.payload)
    assert (advert.kind, advert.name, advert.node_id) == ("REPEATER", "Hill RPT", "424242424242")
    assert (advert.latitude, advert.longitude) == (51.25, -0.5)
    # Transport routes carry four code bytes; 2-byte path hashes double the path length.
    transport = bytes([(4 << 2) | 0x00, 1, 2, 3, 4, 0x42]) + b"\xaa\xbb\xcc\xdd" + raw[2 + 3 :]
    decoded = decode_packet(transport)
    assert (decoded.route, decoded.hops, decoded.path) == (
        "TRANSPORT_FLOOD",
        2,
        b"\xaa\xbb\xcc\xdd",
    )
    for bad in (b"\x11", bytes([0x11, 0xC1]) + b"x" * 10, bytes([0x11, 5, 1])):
        with pytest.raises(ValueError):  # noqa: PT011
            decode_packet(bad)
    nameless = bytes(32) + struct.pack("<I", 1) + bytes(64) + bytes([0x01])
    assert decode_advert(nameless).name is None


def test_meshcore_reports() -> None:
    feed = MeshCoreMqtt(None, meshcore_topics("meshcore", None))
    assert feed.filters == ("meshcore/+/+/packets",)
    raw = encode_advert_packet(0x42, name="Hill RPT", kind=2, position=(51.25, -0.5))
    report: dict[str, JsonValue] = {
        "type": "PACKET",
        "direction": "rx",
        "raw": raw.hex(),
        "SNR": "7",
        "RSSI": "-91",
        "hash": "AB",
        "origin": "my rpt",
    }
    assert feed.handle("meshcore/LHR/KEY/packets", dict(report), NOW)
    assert not feed.report(report, NOW)  # same hash
    assert not feed.report({**report, "direction": "tx", "hash": "AC"}, NOW)
    feed.report({**report, "raw": encode_group_text(0x8B).hex(), "hash": "AD"}, NOW)
    state = feed.log.state(NOW)
    [node] = state.nodes
    assert (node.long_name, node.role, node.snr, node.rssi, node.gateway) == (
        "Hill RPT",
        "REPEATER",
        7.0,
        -91,
        "my rpt",
    )
    [message] = state.messages
    assert (message.channel, message.text) == ("#8B", None)


# -- apps ---------------------------------------------------------------------------------


@dataclass
class EventTester(AppTester):
    events: list[AppEvent] = field(default_factory=list)

    def context(self) -> Any:
        return dataclasses.replace(
            super().context(), _emit_event=self.events.append, app_id=self.app.manifest.id
        )


def meshtastic(**config: Any) -> MeshtasticApp:
    config.setdefault("favourites", ["!a1b2c3d4", "WX01"])
    return MeshtasticApp(MeshtasticConfig(**config))


async def render(
    app: MeshApp[Any], key: str, data: object, size: tuple[int, int], **kw: Any
) -> Any:
    tester = AppTester(app, now=NOW, preferences=kw.get("prefs", HOME), data={key: data})
    await tester.start()
    return tester.render(*size, profile=kw.get("profile", RenderProfile.MATRIX)).image


MESHTASTIC_SCREENS = ("nodes", "messages", "summary", "detail", "map")


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("screen", MESHTASTIC_SCREENS)
async def test_meshtastic_screens(tmp_path: Path, screen: str, size: tuple[int, int]) -> None:
    data = snapshot(SimulatedMesh(51.5, -0.12).sample(NOW), NOW)
    image = await render(meshtastic(screens=[screen]), "meshtastic-mqtt", data, size)
    assert_golden(image, f"meshtastic_{screen}_{size[0]}x{size[1]}", tmp_path)


@pytest.mark.parametrize(
    "state",
    [
        "fixture",
        "privacy_off",
        "privacy_all",
        "sim",
        "stale",
        "waiting",
        "error",
        "empty",
        "no_favourites",
    ],
)
async def test_meshtastic_states(tmp_path: Path, state: str) -> None:
    sim = SimulatedMesh(51.5, -0.12).sample(NOW)
    data: object = snapshot(sim, NOW)
    app = meshtastic(screens=["messages"])
    if state == "fixture":
        data = snapshot(fixture_state()[1], NOW)
        app = meshtastic(screens=["nodes"])
    elif state == "privacy_off":
        app = meshtastic(screens=["messages"], show_direct_text=True)
        data = snapshot(fixture_state()[1], NOW)
    elif state == "privacy_all":
        app = meshtastic(screens=["messages"], show_channel_text=False)
        data = snapshot(fixture_state()[1], NOW)
    elif state == "sim":
        data = snapshot(sim, NOW, simulated=True)
        app = meshtastic(screens=["summary"])
    elif state == "stale":
        data = snapshot(sim, NOW - timedelta(minutes=30), stale_after=timedelta(minutes=10))
        app = meshtastic(screens=["nodes"])
    elif state == "waiting":
        data = None
    elif state == "error":
        data = ConnectionError("MQTT is not set up (Settings → MQTT)")
    elif state == "empty":
        data = snapshot(MeshLog().state(NOW), NOW)
        app = meshtastic(screens=["nodes"])
    elif state == "no_favourites":
        app = MeshtasticApp(MeshtasticConfig(screens=["detail"]))
    image = await render(app, "meshtastic-mqtt", data, (128, 64))
    assert_golden(image, f"meshtastic_state_{state}_128x64", tmp_path)


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("screen", ["nodes", "messages", "summary", "map"])
async def test_meshcore_screens(tmp_path: Path, screen: str, size: tuple[int, int]) -> None:
    data = snapshot(SimulatedMeshCore(51.5, -0.12).sample(NOW), NOW, simulated=True)
    app = MeshCoreApp(MeshCoreConfig(screens=[screen], favourites=["Sim Hilltop RPT"]))
    image = await render(app, "meshcore-mqtt", data, size)
    assert_golden(image, f"meshcore_{screen}_{size[0]}x{size[1]}", tmp_path)


@pytest.mark.parametrize(
    ("profile", "size"),
    [
        (RenderProfile.EINK, (792, 272)),
        (RenderProfile.EINK, (272, 792)),
        (RenderProfile.COLOUR, (800, 480)),
        (RenderProfile.COLOUR, (480, 800)),
    ],
    ids=lambda v: v.value if isinstance(v, RenderProfile) else f"{v[0]}x{v[1]}",
)
@pytest.mark.parametrize("which", ["meshtastic", "meshcore"])
async def test_hires_pages(
    tmp_path: Path, which: str, profile: RenderProfile, size: tuple[int, int]
) -> None:
    if which == "meshtastic":
        app: MeshApp[Any] = meshtastic()
        key, value = "meshtastic-mqtt", SimulatedMesh(51.5, -0.12).sample(NOW)
    else:
        app = MeshCoreApp(MeshCoreConfig())
        key, value = "meshcore-mqtt", SimulatedMeshCore(51.5, -0.12).sample(NOW)
    image = await render(app, key, snapshot(value, NOW), size, profile=profile)
    if profile is RenderProfile.EINK:
        assert_paper(image)
    assert_golden(image, f"{which}_hires_{profile.value}_{size[0]}x{size[1]}", tmp_path)


async def test_meshtastic_events_and_privacy_in_events() -> None:
    feed = MeshtasticMqtt(None, ())
    rows = documented()
    for row in rows[:3]:
        feed.handle(row["topic"], row["payload"], NOW - timedelta(hours=5))
    tester = EventTester(
        meshtastic(favourites=["HILL", "!12345678"]),
        now=NOW,
        preferences=HOME,
        data={"meshtastic-mqtt": feed.log.state(NOW)},
    )
    await tester.start()
    # A favourite already silent for 5 hours is reported lost at once.
    assert [(e.kind, e.title) for e in tester.events] == [("mesh.node_lost", "HILL not heard")]
    tester.events.clear()
    for row in rows[3:]:
        feed.handle(row["topic"], row["payload"], NOW)
    tester.subscriptions["meshtastic-mqtt"].set(snapshot(feed.log.state(NOW), NOW, simulated=True))
    await tester.app.update(UpdateContext(NOW, lambda: None, HOME))
    assert not tester.events
    tester.subscriptions["meshtastic-mqtt"].set(snapshot(feed.log.state(NOW), NOW))
    await tester.app.update(UpdateContext(NOW, lambda: None, HOME))
    kinds = sorted(e.kind for e in tester.events)
    assert kinds == ["mesh.battery_low", "mesh.message", "mesh.message", "mesh.node_new"]
    dm = next(e for e in tester.events if e.kind == "mesh.message" and "DM" in e.title)
    assert dm.detail is None  # direct-message text stays private by default
    assert dm.priority > next(e for e in tester.events if e.kind == "mesh.node_new").priority
    tester.events.clear()
    later = NOW + timedelta(hours=3)
    await tester.app.update(UpdateContext(later, lambda: None, HOME))
    assert sorted(e.kind for e in tester.events) == ["mesh.node_lost", "mesh.node_lost"]


async def test_meshtastic_mention_filter_and_state() -> None:
    app = meshtastic(mention="m0abc")
    assert app._message_matches("hello M0ABC", "LongFast", direct=False)
    assert not app._message_matches("hello all", "LongFast", direct=False)
    assert app._message_matches(None, "LongFast", direct=True)
    tester = AppTester(app, now=NOW, preferences=HOME, data={"meshtastic-mqtt": fixture_state()[1]})
    await tester.start()
    state = tester.app.state()
    assert state["receive_only"] is True
    assert {m["text"] for m in state["messages"]} == {"Hello mesh from the hill", None}
    provider = tester.subscriptions["meshtastic-mqtt"].provider
    assert provider.params == ("msh/EU_868/2/json/+/+",)
    assert isinstance(provider, MeshtasticMqtt)
    assert provider.bus is None  # no MQTT service in tests: listen() reports it


def test_meshtastic_config_validation() -> None:
    assert MeshtasticConfig(channels=["LongFast", "LongFast"]).channels == ["LongFast"]
    with pytest.raises(ValueError, match="channel"):
        MeshtasticConfig(channels=["Long Fast"])
    with pytest.raises(ValueError, match="root_topic"):
        MeshtasticConfig(root_topic="msh/#")
    assert MeshtasticConfig(mention="  ").mention is None
