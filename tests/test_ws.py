from __future__ import annotations

import io
import time
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from starlette.websockets import WebSocketDisconnect

from pixelhub.api import create_app
from pixelhub.apps import BUILTIN_APPS
from pixelhub.registry import build_registry
from tests.fakes import FakeClock, SecondsApp

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from pixelhub.api.hub import Hub
    from pixelhub.config import Settings


@pytest.fixture
def client(make_settings: Callable[..., Settings]) -> Iterator[TestClient]:
    settings = make_settings(fixed_time="2026-11-28T21:47:38Z", display={"brightness": 70})
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def hub_of(client: TestClient) -> Hub:
    hub: Hub = client.app.state.hub  # type: ignore[attr-defined]
    return hub


def wait_for(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 2
    while not condition():
        assert time.monotonic() < deadline, "condition not met in time"
        time.sleep(0.005)


def test_hello_then_current_frame(client: TestClient) -> None:
    with client.websocket_connect("/ws/display") as ws:
        assert ws.receive_json() == {
            "type": "hello",
            "protocol": 1,
            "width": 128,
            "height": 64,
            "app": "clock",
            "brightness": 70,
        }
        frame = ws.receive_bytes()
    assert len(frame) == 128 * 64 * 3
    png = Image.open(io.BytesIO(client.get("/api/display/frame.png").content))
    assert png.convert("RGB").tobytes() == frame


def test_preview_app_and_size(client: TestClient) -> None:
    with client.websocket_connect("/ws/display?app=testpattern&w=64&h=32") as ws:
        hello = ws.receive_json()
        assert (hello["app"], hello["width"], hello["height"]) == ("testpattern", 64, 32)
        assert len(ws.receive_bytes()) == 64 * 32 * 3
    with client.websocket_connect("/ws/display?w=96") as ws:
        hello = ws.receive_json()
        assert (hello["width"], hello["height"]) == (96, 64)


@pytest.mark.parametrize(
    ("query", "reason"),
    [
        ("w=4", "w must be an integer from 8 to 512"),
        ("h=513", "h must be an integer from 8 to 512"),
        ("w=wide", "w must be an integer from 8 to 512"),
        ("app=nope", "unknown app 'nope'"),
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


def test_client_disconnect_stops_session(client: TestClient) -> None:
    engine = hub_of(client).engine
    with client.websocket_connect("/ws/display") as ws:
        ws.receive_json()
        ws.receive_bytes()
        assert len(engine.sessions()) == 1
        assert engine.is_running("clock")
    wait_for(lambda: engine.sessions() == [] and not engine.is_running("clock"))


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


def test_new_frame_sent_on_every_change(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(default_app="seconds")
    clock = FakeClock()
    app = create_app(
        settings, registry=build_registry(settings, [*BUILTIN_APPS, SecondsApp]), clock=clock
    )
    with TestClient(app) as client, client.websocket_connect("/ws/display?w=64&h=8") as ws:
        assert ws.receive_json()["app"] == "seconds"
        first = ws.receive_bytes()
        client.portal.call(clock.advance, 1.0)  # type: ignore[union-attr]
        second = ws.receive_bytes()
        assert first != second
        assert len(second) == 64 * 8 * 3
