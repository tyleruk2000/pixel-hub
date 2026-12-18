"""Apps, display, automation, diagnostics, system and events through the HTTP API."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.apps import BUILTIN_APPS
from pixelhub.sdk import AppManifest, AppPlugin, Canvas, NoConfig, RenderContext
from tests.apiclient import hub_of, running
from tests.fakes import FakeClock

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig


class ChattyApp(AppPlugin[NoConfig]):
    manifest = AppManifest(id="chatty", name="Chatty", version="1.0.0")

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        logging.getLogger(__name__).info("rendered at %s", ctx.now.isoformat())
        canvas.pixel(0, 0, (1, 1, 1))


@pytest.fixture
def client(make_boot: Callable[..., BootConfig]) -> Iterator[TestClient]:
    with running(make_boot()) as test_client:
        yield test_client


def frame(client: TestClient, app: str = "clock") -> bytes:
    response = client.get(f"/api/display/frame.png?app={app}")
    assert response.status_code == 200
    content: bytes = response.content
    return content


def test_list_and_get_apps(client: TestClient) -> None:
    apps = client.get("/api/apps").json()
    assert [a["id"] for a in apps] == [
        "clock",
        "world_clocks",
        "countdown",
        "timers",
        "message",
        "sun_moon",
        "weather",
        "tiles",
        "feed",
        "metar",
        "aircraft",
        "airport_board",
        "hf-conditions",
        "satellites",
        "aprs",
        "meshtastic",
        "meshcore",
        "uk_rail",
        "tfl",
        "f1",
        "iracing",
        "flightsim",
        "animations",
        "testpattern",
    ]
    clock = apps[0]
    assert clock["enabled"] is True
    assert clock["active"] is True
    assert clock["renderable"] is True
    assert clock["source"] == "builtin"
    assert clock["config"]["color"] == "#ffb000"
    assert clock["config_schema"]["properties"]["color"]["format"] == "color"
    timezone = clock["config_schema"]["properties"]["timezone"]["anyOf"][0]
    assert timezone["format"] == "timezone"
    assert client.get("/api/apps/clock").json() == clock
    assert client.get("/api/apps/nope").status_code == 404
    assert client.get("/api/apps/setup").status_code == 404


def test_config_is_validated_saved_and_applied_live(client: TestClient) -> None:
    before = frame(client)
    bad = client.put(
        "/api/apps/clock/config", json={"config": {"color": "plaid", "hour_format": 7}}
    )
    assert bad.status_code == 422
    fields = {tuple(e["loc"]): e["msg"] for e in bad.json()["detail"]}
    assert set(fields) == {("body", "config", "color"), ("body", "config", "hour_format")}
    assert "not a colour" in fields["body", "config", "color"]

    with client.websocket_connect("/ws/display?app=clock") as preview:
        preview.receive_json()
        first = preview.receive_bytes()
        response = client.put("/api/apps/clock/config", json={"config": {"color": "green"}})
        assert response.status_code == 200
        assert response.json()["config"]["color"] == "#00ff00"
        assert preview.receive_bytes() != first  # running preview re-rendered with new config
    assert frame(client) != before
    assert hub_of(client).store.apps()["clock"].config == {"color": "#00ff00"}  # defaults omitted
    events = [e["message"] for e in client.get("/api/events").json()]
    assert "Clock settings saved" in events


def test_enable_disable(client: TestClient) -> None:
    response = client.put("/api/apps/testpattern/enabled", json={"enabled": False})
    assert response.json()["enabled"] is False
    refused = client.post("/api/display/active", json={"app": "testpattern"})
    assert refused.status_code == 422
    assert "disabled" in refused.json()["detail"]
    for app in (
        "clock",
        "weather",
        "tiles",
        "feed",
        "metar",
        "aircraft",
        "airport_board",
        "hf-conditions",
        "satellites",
        "aprs",
        "meshtastic",
        "meshcore",
        "uk_rail",
        "tfl",
        "f1",
        "iracing",
        "flightsim",
        "world_clocks",
        "countdown",
        "timers",
        "message",
        "sun_moon",
        "animations",
    ):
        client.put(f"/api/apps/{app}/enabled", json={"enabled": False})
    assert client.get("/api/display").json()["active_app"] == "clock"  # idle screen, never blank
    assert client.get("/api/automation").json()["status"]["mode"] == "idle"


def test_app_logs_are_captured_per_app(
    make_boot: Callable[..., BootConfig], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)  # as `pixelhub run` does by default
    with running(make_boot(), builtins=[*BUILTIN_APPS, ChattyApp]) as client:
        frame(client, "chatty")
        lines = client.get("/api/apps/chatty/logs").json()
        assert any(line["message"].startswith("rendered at") for line in lines)
        assert any(line["message"] == "app chatty started" for line in lines)  # engine, tagged
        assert client.get("/api/apps/clock/logs").json() == []


def test_app_state(client: TestClient) -> None:
    frame(client)
    body = client.get("/api/apps/clock/state").json()
    assert body["app"] == "clock"
    assert body["state"]["time"]


def test_display_settings_and_validation(client: TestClient) -> None:
    settings = client.get("/api/display/settings").json()
    assert settings == {"width": 128, "height": 64, "brightness": 100, "rotation": 0}
    for bad in [
        {**settings, "rotation": 45},
        {**settings, "brightness": 101},
        {**settings, "width": 4},
    ]:
        assert client.put("/api/display/settings", json=bad).status_code == 422
    tiny = client.put("/api/display/settings", json={**settings, "width": 16, "height": 16})
    assert tiny.status_code == 422
    assert "idle clock" in tiny.json()["detail"]
    dim = client.put("/api/display/settings", json={**settings, "brightness": 30})
    assert dim.json()["brightness"] == 30
    assert hub_of(client).engine.brightness == 30


def rotation(*items: dict[str, Any], dwell: int = 10) -> dict[str, Any]:
    """Automation settings whose default is one rotating playlist."""
    return {
        "playlists": [
            {"id": "default", "name": "Default", "default_dwell_s": dwell, "items": items}
        ],
        "default": {"kind": "playlist", "playlist": "default"},
    }


def test_manual_selection_pins_until_resumed(client: TestClient) -> None:
    body = rotation({"app": "clock"}, {"app": "testpattern"})
    assert client.put("/api/automation", json=body).status_code == 200
    status = client.post("/api/display/active", json={"app": "testpattern"}).json()
    assert (status["active"], status["mode"]) == ("testpattern", "pin")
    assert status["reason"]["label"] == "Pinned"
    assert status["pin"] == {"app": "testpattern", "until": None}  # no rules: until resumed
    assert client.post("/api/display/active", json={"app": "nope"}).status_code == 404
    resumed = client.delete("/api/display/active", headers={"content-type": "application/json"})
    assert (resumed.json()["mode"], resumed.json()["reason"]["label"]) == (
        "default",
        "Default: Default",
    )


def test_rotation_switches_on_schedule(make_boot: Callable[..., BootConfig]) -> None:
    clock = FakeClock()
    with running(make_boot(), clock=clock) as client:
        body = rotation({"app": "clock"}, {"app": "testpattern", "duration_s": 5})
        response = client.put("/api/automation", json=body).json()
        assert response["status"]["mode"] == "default"
        assert response["status"]["playlist_index"] == 0
        assert response["status"]["next_app"] == "testpattern"
        with client.websocket_connect("/ws/display") as ws:
            assert ws.receive_json()["app"] == "clock"
            client.portal.call(clock.advance, 10)  # type: ignore[union-attr]
            message = ws.receive()
            while message.get("text") is None:
                message = ws.receive()
            assert '"app":"testpattern"' in message["text"].replace(" ", "")
        client.portal.call(clock.advance, 5)  # type: ignore[union-attr]
        assert client.get("/api/display").json()["active_app"] == "clock"
        unknown = client.put("/api/automation", json=rotation({"app": "nope"}))
        assert unknown.status_code == 422
        assert unknown.json()["detail"][0]["loc"] == ["body", "playlists", 0, "items", 0, "app"]
        bad = client.put("/api/automation", json=rotation({"app": "clock"}, dwell=1))
        assert bad.status_code == 422
        assert bad.json()["detail"][0]["loc"] == ["body", "playlists", 0, "default_dwell_s"]


def test_test_pattern_override_returns(make_boot: Callable[..., BootConfig]) -> None:
    clock = FakeClock()
    with running(make_boot(), clock=clock) as client:
        client.put("/api/apps/testpattern/enabled", json={"enabled": False})  # still allowed
        status = client.post("/api/diagnostics/test-pattern", json={"duration_s": 30}).json()
        assert status["mode"] == "override"
        assert status["override"]["app"] == "testpattern"
        assert client.get("/api/display").json()["active_app"] == "testpattern"
        client.portal.call(clock.advance, 30)  # type: ignore[union-attr]
        assert client.get("/api/display").json()["active_app"] == "clock"
        client.post("/api/diagnostics/test-pattern", json={})
        response = client.delete(
            "/api/diagnostics/test-pattern", headers={"content-type": "application/json"}
        )
        assert response.status_code == 204
        assert client.get("/api/display").json()["active_app"] == "clock"
        assert (
            client.post("/api/diagnostics/test-pattern", json={"duration_s": 1}).status_code == 422
        )


def test_system_info(client: TestClient) -> None:
    info = client.get("/api/system").json()
    for key in ["version", "hostname", "cpu_percent", "memory", "uptime_s", "network", "disk"]:
        assert key in info
    assert info["memory"]["process_rss"] > 0


def test_events_are_recorded(client: TestClient) -> None:
    client.post("/api/display/active", json={"app": "testpattern"})
    events: list[dict[str, Any]] = client.get("/api/events").json()
    assert events[0]["kind"] == "app.switched"
    assert events[0]["message"] == "Showing Test pattern (Pinned)"
    assert any(e["kind"] == "auth" for e in events)
