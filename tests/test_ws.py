from __future__ import annotations

import io
import json
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image
from starlette.websockets import WebSocketDisconnect

from pixelhub.api.ws import event_stream
from pixelhub.apps import BUILTIN_APPS
from tests.apiclient import hub_of, running, wait_for
from tests.fakes import FakeClock, SecondsApp

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fastapi.testclient import TestClient
    from starlette.testclient import WebSocketTestSession

    from pixelhub.config import BootConfig

DISPLAY = {"width": 128, "height": 64, "brightness": 70, "rotation": 0}


@pytest.fixture
def client(make_boot: Callable[..., BootConfig]) -> Iterator[TestClient]:
    with running(make_boot()) as test_client:
        assert test_client.put("/api/display/settings", json=DISPLAY).status_code == 200
        yield test_client


def hello(app: str, width: int = 128, height: int = 64, brightness: int = 70) -> dict[str, object]:
    return {
        "type": "hello",
        "protocol": 1,
        "width": width,
        "height": height,
        "app": app,
        "brightness": brightness,
    }


def test_hello_then_current_frame(client: TestClient) -> None:
    with client.websocket_connect("/ws/display") as ws:
        assert ws.receive_json() == hello("clock")
        frame = ws.receive_bytes()
    assert len(frame) == 128 * 64 * 3
    png = Image.open(io.BytesIO(client.get("/api/display/frame.png").content))
    assert png.convert("RGB").tobytes() == frame


def test_preview_app_and_size(client: TestClient) -> None:
    with client.websocket_connect("/ws/display?app=testpattern&w=64&h=32") as ws:
        assert ws.receive_json() == hello("testpattern", 64, 32)
        assert len(ws.receive_bytes()) == 64 * 32 * 3
    with client.websocket_connect("/ws/display?w=96") as ws:
        message = ws.receive_json()
        assert (message["width"], message["height"]) == (96, 64)


@pytest.mark.parametrize(
    ("query", "reason"),
    [
        ("w=4", "w must be an integer from 8 to 512"),
        ("h=513", "h must be an integer from 8 to 512"),
        ("w=wide", "w must be an integer from 8 to 512"),
        ("app=nope", "unknown app 'nope'"),
        ("app=setup", "unknown app 'setup'"),
        ("app=clock&w=16&h=8", "app 'clock' needs at least 32x16, got 16x8"),
    ],
)
def test_invalid_requests_close_with_policy_violation(
    client: TestClient, query: str, reason: str
) -> None:
    with (
        client.websocket_connect(f"/ws/display?{query}") as ws,
        pytest.raises(WebSocketDisconnect) as info,
    ):
        ws.receive_json()
    assert info.value.code == 1008
    assert info.value.reason == reason
    assert hub_of(client).engine.sessions() == []


def test_switching_app_resends_hello_to_main_display_but_not_previews(client: TestClient) -> None:
    with (
        client.websocket_connect("/ws/display") as main,
        client.websocket_connect("/ws/display?app=clock") as preview,
        client.websocket_connect("/ws/display?monitor=1") as monitor,
    ):
        monitor.receive_json()
        for ws in (main, preview):
            assert ws.receive_json()["app"] == "clock"
            ws.receive_bytes()
        assert client.post("/api/display/active", json={"app": "testpattern"}).status_code == 200
        assert main.receive_json() == hello("testpattern")
        assert len(main.receive_bytes()) == 128 * 64 * 3
        assert [c["kind"] for c in client.get("/api/display/clients").json()] == [
            "main",
            "preview",
            "monitor",
        ]
        connects = [e for e in hub_of(client).events.recent() if e.kind == "display.connected"]
        assert connects[0].repeats == 1  # only the main display announced itself
    engine = hub_of(client).engine
    wait_for(lambda: engine.sessions() == [])


def next_text(ws: WebSocketTestSession) -> dict[str, object]:
    """The next JSON message, skipping frames that were already in flight."""
    while True:
        message = ws.receive()
        if message.get("text") is not None:
            parsed: dict[str, object] = json.loads(message["text"])
            return parsed


def test_geometry_and_brightness_changes_resend_hello(client: TestClient) -> None:
    with client.websocket_connect("/ws/display") as ws:
        ws.receive_json()
        ws.receive_bytes()
        dim = {**DISPLAY, "brightness": 20}
        assert client.put("/api/display/settings", json=dim).status_code == 200
        assert next_text(ws) == hello("clock", brightness=20)
        portrait = {**dim, "rotation": 90}
        assert client.put("/api/display/settings", json=portrait).status_code == 200
        assert next_text(ws) == hello("clock", 64, 128, 20)
        assert len(ws.receive_bytes()) == 64 * 128 * 3
        # Mounted the other way round: the upright size is unchanged, so no new hello.
        assert (
            client.put("/api/display/settings", json={**portrait, "rotation": 270}).status_code
            == 200
        )
        assert client.put("/api/display/settings", json={**dim, "width": 64}).status_code == 200
        assert next_text(ws) == hello("clock", 64, 64, 20)


def test_main_display_live_before_optional_setup(make_boot: Callable[..., BootConfig]) -> None:
    with (
        running(make_boot(), logged_in=False) as client,
        client.websocket_connect("/ws/display") as ws,
    ):
        assert ws.receive_json()["app"] == "clock"
        assert ws.receive_bytes()
        assert client.post("/api/session", json={}).is_success
        assert client.post("/api/setup", json={}).is_success
        assert client.get("/api/display").json()["active_app"] == "clock"


def test_client_disconnect_stops_session(client: TestClient) -> None:
    engine = hub_of(client).engine
    with client.websocket_connect("/ws/display") as ws:
        ws.receive_json()
        ws.receive_bytes()
        assert len(engine.sessions()) == 1
        assert engine.is_running("clock")
    wait_for(lambda: engine.sessions() == [] and not engine.is_running("clock"))
    kinds = [e["kind"] for e in client.get("/api/events").json()]
    assert "display.connected" in kinds
    wait_for(lambda: "display.disconnected" in [e.kind for e in hub_of(client).events.recent()])


def test_two_clients_share_one_session(client: TestClient) -> None:
    engine = hub_of(client).engine
    with client.websocket_connect("/ws/display") as a, client.websocket_connect("/ws/display") as b:
        for ws in (a, b):
            ws.receive_json()
            ws.receive_bytes()
        assert len(engine.sessions()) == 1


def test_server_shutdown_closes_with_going_away(client: TestClient) -> None:
    with client.websocket_connect("/ws/display") as ws:
        ws.receive_json()
        ws.receive_bytes()
        client.portal.call(hub_of(client).engine.shutdown)  # type: ignore[union-attr]
        with pytest.raises(WebSocketDisconnect) as info:
            ws.receive_bytes()
    assert info.value.code == 1001


def test_new_frame_sent_on_every_change(make_boot: Callable[..., BootConfig]) -> None:
    clock = FakeClock()
    boot = make_boot()
    with (
        running(boot, builtins=[*BUILTIN_APPS, SecondsApp], clock=clock) as client,
        client.websocket_connect("/ws/display?app=seconds&w=64&h=8") as ws,
    ):
        assert ws.receive_json()["app"] == "seconds"
        first = ws.receive_bytes()
        client.portal.call(clock.advance, 1.0)  # type: ignore[union-attr]
        second = ws.receive_bytes()
        assert first != second
        assert len(second) == 64 * 8 * 3


def test_events_socket_requires_session_and_same_origin(client: TestClient) -> None:
    evil = {"origin": "http://evil.example"}
    with (
        pytest.raises(WebSocketDisconnect) as info,
        client.websocket_connect("/ws/events", headers=evil),
    ):
        pass
    assert info.value.code == 1008

    with client.websocket_connect("/ws/events", headers={"origin": "http://testserver"}) as ws:
        snapshot = ws.receive_json()
        assert snapshot["type"] == "snapshot"
        assert any(e["kind"] == "auth" for e in snapshot["events"])
        assert (
            client.put("/api/apps/testpattern/enabled", json={"enabled": False}).status_code == 200
        )
        message = ws.receive_json()
        assert message["type"] == "event"
        assert message["event"]["message"] == "Test pattern disabled"

    client.cookies.clear()
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws/events"):
        pass


@pytest.mark.parametrize("closing", [True, False])
async def test_event_snapshot_on_abandoned_handshake(closing: bool) -> None:
    socket = MagicMock(headers={})
    socket.accept = AsyncMock()
    socket.receive = AsyncMock(return_value={"type": "websocket.disconnect"})
    reason = (
        (
            "Expected ASGI message 'websocket.accept', 'websocket.close' "
            "or 'websocket.http.response.start' but got 'websocket.send'."
        )
        if closing
        else "unrelated"
    )
    socket.send_json = AsyncMock(side_effect=RuntimeError(reason))
    hub = MagicMock()
    with patch("pixelhub.api.ws.is_authenticated", return_value=True):
        if closing:
            await event_stream(socket, hub)
        else:
            with pytest.raises(RuntimeError, match="unrelated"):
                await event_stream(socket, hub)
    socket.accept.assert_awaited_once()
    hub.events.unsubscribe.assert_called_once_with(hub.events.subscribe.return_value)
