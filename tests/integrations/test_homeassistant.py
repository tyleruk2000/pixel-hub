"""Home Assistant against a fake server: WebSocket auth, subscribe_entities with the
compressed state format, pings, reconnect, the REST fallback, the entity picker and
tests, the SSRF guard. There is no real Home Assistant here; the fake follows the
documented protocol (developers.home-assistant.io, WebSocket API)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from wsproto import ConnectionType, WSConnection
from wsproto.events import AcceptConnection, CloseConnection, Request, TextMessage

from pixelhub.integrations.homeassistant import service as ha_service
from pixelhub.integrations.homeassistant.service import (
    HaEntity,
    HaLink,
    HomeAssistant,
    full_state,
)
from pixelhub.integrations.settings import HomeAssistantSettings
from pixelhub.providers import ProviderManager, ProviderState
from tests.integrations.mqtt_helpers import eventually

TOKEN = "long-lived-token"


async def loopback(_host: str, _port: int) -> Sequence[str]:
    return ["127.0.0.1"]


class FakeHA:
    """Speaks just enough of the WebSocket API; records what clients send."""

    def __init__(self) -> None:
        self.received: list[dict[str, Any]] = []
        self.clients: list[asyncio.StreamWriter] = []
        self.subscriptions: dict[asyncio.StreamWriter, tuple[WSConnection, int]] = {}
        self.answer_pings = True
        self.server: asyncio.Server | None = None
        self.port = 0
        self.states = {
            "sensor.outdoor": {"s": "7.5", "a": {"unit_of_measurement": "°C"}, "lc": 1764417600.0},
            "switch.pump": {"s": "off", "a": {"friendly_name": "Pump"}, "lc": 1764417600.0},
        }

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", self.port)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        assert self.server is not None
        self.server.close()
        for writer in self.clients:
            writer.close()
        self.clients.clear()
        self.subscriptions.clear()

    async def _send(self, ws: WSConnection, writer: asyncio.StreamWriter, message: object) -> None:
        writer.write(ws.send(TextMessage(data=json.dumps(message))))
        await writer.drain()

    async def push(self, event: dict[str, Any]) -> None:
        for writer, (ws, sub_id) in list(self.subscriptions.items()):
            await self._send(ws, writer, {"id": sub_id, "type": "event", "event": event})

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.clients.append(writer)
        ws = WSConnection(ConnectionType.SERVER)
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    return
                ws.receive_data(data)
                for event in ws.events():
                    if isinstance(event, Request):
                        assert event.target == "/api/websocket"
                        writer.write(ws.send(AcceptConnection()))
                        await self._send(
                            ws, writer, {"type": "auth_required", "ha_version": "2026.11.3"}
                        )
                    elif isinstance(event, TextMessage):
                        await self._handle(ws, writer, json.loads(event.data))
                    elif isinstance(event, CloseConnection):
                        return
                await writer.drain()
        except (ConnectionError, OSError):
            return

    async def _handle(
        self, ws: WSConnection, writer: asyncio.StreamWriter, message: dict[str, Any]
    ) -> None:
        self.received.append(message)
        kind = message.get("type")
        if kind == "auth":
            if message.get("access_token") == TOKEN:
                await self._send(ws, writer, {"type": "auth_ok", "ha_version": "2026.11.3"})
            else:
                await self._send(
                    ws,
                    writer,
                    {"type": "auth_invalid", "message": "Invalid access token or password"},
                )
        elif kind == "ping" and self.answer_pings:
            await self._send(ws, writer, {"id": message["id"], "type": "pong"})
        elif kind == "subscribe_entities":
            self.subscriptions[writer] = (ws, message["id"])
            await self._send(
                ws, writer, {"id": message["id"], "type": "result", "success": True, "result": None}
            )
            added = {e: self.states[e] for e in message["entity_ids"] if e in self.states}
            await self._send(
                ws, writer, {"id": message["id"], "type": "event", "event": {"a": added}}
            )
        elif kind == "unsubscribe_events":
            self.subscriptions.pop(writer, None)
            await self._send(ws, writer, {"id": message["id"], "type": "result", "success": True})


def state_of(value: object) -> object:
    assert isinstance(value, dict)
    return value["state"]


def settings(port: int) -> HomeAssistantSettings:
    return HomeAssistantSettings(enabled=True, url=f"http://ha.test:{port}", allow_private=True)


def now() -> datetime:
    return datetime.now(UTC)


async def fast_sleep(_seconds: float) -> None:
    await asyncio.sleep(0.02)


@pytest.fixture
async def fake() -> Any:
    server = FakeHA()
    await server.start()
    yield server
    await server.stop()


async def test_auth_subscribe_changes_and_unwatch(fake: FakeHA) -> None:
    ha = HomeAssistant(now=now, resolver=loopback, sleep=fast_sleep)
    seen: list[Any] = []
    remove = ha.watch("sensor.outdoor", lambda state, _at: seen.append(state))
    await ha.configure((settings(fake.port), TOKEN))
    try:
        await eventually(lambda: bool(seen))
        assert ha.status().state is HaLink.CONNECTED
        assert ha.status().version == "2026.11.3"
        assert seen[0] == {
            "state": "7.5",
            "attributes": {"unit_of_measurement": "°C"},
            "last_changed": "2025-11-29T12:00:00+00:00",
        }
        auth = next(m for m in fake.received if m["type"] == "auth")
        assert auth == {"type": "auth", "access_token": TOKEN}
        subscribe = next(m for m in fake.received if m["type"] == "subscribe_entities")
        assert subscribe["entity_ids"] == ["sensor.outdoor"]  # only what is in use
        await fake.push(
            {"c": {"sensor.outdoor": {"+": {"s": "8.0", "a": {"x": 1}, "lc": 1764418000.0}}}}
        )
        await eventually(lambda: seen[-1]["state"] == "8.0")
        assert seen[-1]["attributes"] == {"unit_of_measurement": "°C", "x": 1}
        await fake.push({"c": {"sensor.outdoor": {"-": {"a": ["x"]}}}})
        await eventually(lambda: seen[-1]["attributes"] == {"unit_of_measurement": "°C"})
        remove()
        await eventually(lambda: any(m["type"] == "unsubscribe_events" for m in fake.received))
    finally:
        await ha.configure(None)
    assert ha.status().state is HaLink.DISABLED


async def test_bad_token_is_an_error_without_fallback(fake: FakeHA) -> None:
    ha = HomeAssistant(now=now, resolver=loopback, sleep=fast_sleep)
    await ha.configure((settings(fake.port), "wrong"))
    try:
        await eventually(lambda: ha.status().state is HaLink.ERROR)
        assert ha.status().last_error == "access token rejected: Invalid access token or password"
    finally:
        await ha.configure(None)


async def test_reconnect_after_the_server_goes_away(fake: FakeHA) -> None:
    ha = HomeAssistant(now=now, resolver=loopback, sleep=fast_sleep, rng=lambda: 1.0)
    seen: list[Any] = []
    ha.watch("switch.pump", lambda state, _at: seen.append(state_of(state)))
    await ha.configure((settings(fake.port), TOKEN))
    try:
        await eventually(lambda: seen == ["off"])
        await fake.stop()
        await eventually(lambda: ha.status().state is not HaLink.CONNECTED)
        fake.states["switch.pump"] = {"s": "on", "a": {}, "lc": 1764418000.0}
        await fake.start()
        await eventually(lambda: seen[-1] == "on", timeout=8)
        assert ha.status().state is HaLink.CONNECTED
    finally:
        await ha.configure(None)


async def test_missing_pongs_drop_the_connection(
    fake: FakeHA, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ha_service, "PING_S", 0.05)
    monkeypatch.setattr(ha_service, "PONG_TIMEOUT", 0.1)
    fake.answer_pings = False
    ha = HomeAssistant(now=now, resolver=loopback, sleep=fast_sleep)
    ha.watch("switch.pump", lambda _s, _at: None)
    await ha.configure((settings(fake.port), TOKEN))
    try:
        await eventually(lambda: "stopped answering pings" in (ha.status().last_error or ""))
    finally:
        await ha.configure(None)


async def test_entity_provider_freshness_follows_the_link(fake: FakeHA) -> None:
    ha = HomeAssistant(now=now, resolver=loopback, sleep=fast_sleep)
    manager = ProviderManager()
    manager.start()
    await ha.configure((settings(fake.port), TOKEN))
    try:
        sub = manager.subscribe(HaEntity(ha, "sensor.outdoor"))
        await eventually(lambda: sub.snapshot is not None)
        assert sub.status().state is ProviderState.OK
        assert sub.snapshot is not None
        assert sub.snapshot.value["state"] == "7.5"  # type: ignore[index,call-overload]
        await fake.stop()
        await eventually(lambda: sub.status().state is ProviderState.ERROR)
        sub.close()
    finally:
        await manager.aclose()
        await ha.configure(None)


def rest(handler_log: list[httpx.Request], *, status: int = 200) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:  # noqa: PLR0911
        handler_log.append(request)
        if request.headers.get("authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401)
        path = request.url.path
        if path == "/api/config":
            return httpx.Response(status, json={"version": "2026.11.3", "location_name": "Home"})
        if path == "/api/":
            return httpx.Response(200, json={"message": "API running."})
        if path == "/api/states":
            return httpx.Response(
                200,
                json=[
                    {
                        "entity_id": "sensor.solar_power",
                        "state": "1234",
                        "attributes": {"friendly_name": "Solar power", "unit_of_measurement": "W"},
                    },
                    {"entity_id": "light.kitchen", "state": "on", "attributes": {}},
                    {"bad": "row"},
                ],
            )
        if path.startswith("/api/states/"):
            entity = path.rsplit("/", 1)[-1]
            if entity == "sensor.solar_power":
                return httpx.Response(
                    200,
                    json={
                        "entity_id": entity,
                        "state": "1500",
                        "attributes": {},
                        "last_changed": "2026-11-29T10:00:00+00:00",
                    },
                )
            return httpx.Response(404)
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def test_rest_test_entities_state_and_ssrf() -> None:
    log: list[httpx.Request] = []
    ha = HomeAssistant(now=now, resolver=loopback, transport=rest(log))
    good = await ha.test(settings(8123), TOKEN)
    assert (good.ok, good.message) == (True, "connected to Home (Home Assistant 2026.11.3)")
    assert log[0].url.host == "127.0.0.1"  # pinned by the guard
    assert log[0].headers["host"] == "ha.test:8123"
    bad = await ha.test(settings(8123), "nope")
    assert (bad.ok, bad.message) == (False, "the access token was rejected")
    public_only = HomeAssistantSettings(enabled=True, url="http://ha.test:8123")
    blocked = await ha.test(public_only, TOKEN)
    assert not blocked.ok
    assert "not a public address" in blocked.message
    ha._connection = (settings(8123), TOKEN)  # entity listing needs a configured connection
    entities = await ha.entities("solar")
    assert [(e.entity_id, e.name, e.state, e.unit) for e in entities] == [
        ("sensor.solar_power", "Solar power", "1234", "W")
    ]
    assert [e.entity_id for e in await ha.entities()] == ["light.kitchen", "sensor.solar_power"]
    state = await ha.state("sensor.solar_power")
    assert state == {"state": "1500", "attributes": {}, "last_changed": "2026-11-29T10:00:00+00:00"}
    assert await ha.state("sensor.unknown") is None


async def test_rest_polling_when_the_websocket_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ha_service, "POLL_PERIOD", 0.5)
    log: list[httpx.Request] = []
    ha = HomeAssistant(now=now, resolver=loopback, transport=rest(log), sleep=fast_sleep)
    seen: list[Any] = []
    ha.watch("sensor.solar_power", lambda state, _at: seen.append(state_of(state)))
    await ha.configure((settings(1), TOKEN))  # nothing listens on port 1: no WebSocket
    try:
        await eventually(lambda: bool(seen), timeout=8)
        assert seen[0] == "1500"
        assert any(r.url.path == "/api/states/sensor.solar_power" for r in log)
    finally:
        await ha.configure(None)


def test_full_state_handles_partial_payloads() -> None:
    assert full_state({}) == {"state": "", "attributes": {}, "last_changed": None}
    assert full_state({"s": 5, "a": [], "lc": "x"})["state"] == "5"
    assert timedelta(0) == timedelta(0)
