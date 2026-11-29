"""General settings, credentials, backup and restore."""

from __future__ import annotations

import io
import json
from typing import TYPE_CHECKING, Any

import pytest
from PIL import Image

from tests.apiclient import hub_of, running

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig

JSON = {"content-type": "application/json"}


@pytest.fixture
def client(make_boot: Callable[..., BootConfig]) -> Iterator[TestClient]:
    with running(make_boot()) as test_client:
        yield test_client


def clock_state(client: TestClient) -> dict[str, Any]:
    client.get("/api/display/frame.png")
    state: dict[str, Any] = client.get("/api/apps/clock/state").json()["state"]
    return state


def test_general_settings_drive_the_clock(client: TestClient) -> None:
    assert client.get("/api/settings/general").json() == {
        "location": {"name": "", "latitude": None, "longitude": None},
        "timezone": None,
        "units": "metric",
        "hour_format": 24,
    }
    general = {
        "location": {"name": "Tokyo", "latitude": 35.68, "longitude": 139.76},
        "timezone": "Asia/Tokyo",
        "units": "metric",
        "hour_format": 12,
    }
    assert client.put("/api/settings/general", json=general).status_code == 200
    state = clock_state(client)
    assert (state["time"], state["meridiem"]) == ("6:47", "AM")  # 21:47 UTC is 06:47 in Tokyo
    preferences = hub_of(client).engine.preferences
    assert preferences.location is not None
    assert preferences.location.name == "Tokyo"
    # The clock's own config wins over the system setting.
    client.put(
        "/api/apps/clock/config", json={"config": {"timezone": "Europe/London", "hour_format": 24}}
    )
    assert clock_state(client)["time"] == "21:47"


@pytest.mark.parametrize(
    "patch",
    [
        {"timezone": "Mars/Olympus"},
        {"units": "furlongs"},
        {"hour_format": 13},
        {"location": {"name": "x", "latitude": 91, "longitude": 0}},
        {"location": {"name": "x", "latitude": 10, "longitude": None}},
    ],
)
def test_general_settings_validation(client: TestClient, patch: dict[str, Any]) -> None:
    assert client.put("/api/settings/general", json=patch).status_code == 422


def test_secrets_are_write_only(client: TestClient) -> None:
    assert client.get("/api/settings/secrets").json() == []
    response = client.put("/api/settings/secrets/openweather.api_key", json={"value": "hunter2"})
    assert response.status_code == 204
    listed = client.get("/api/settings/secrets").json()
    assert [(s["name"], s["is_set"]) for s in listed] == [("openweather.api_key", True)]
    assert "hunter2" not in json.dumps(listed)
    assert "hunter2" not in client.get("/api/settings/backup").text
    assert hub_of(client).store.secret("openweather.api_key") == "hunter2"
    for bad in ["..%2Fetc", "a b", "x" * 65, ".hidden"]:
        status = client.put(f"/api/settings/secrets/{bad}", json={"value": "v"}).status_code
        assert 400 <= status < 500
    assert len(client.get("/api/settings/secrets").json()) == 1
    assert client.put("/api/settings/secrets/k", json={"value": ""}).status_code == 422
    assert (
        client.delete("/api/settings/secrets/openweather.api_key", headers=JSON).status_code == 204
    )
    assert (
        client.delete("/api/settings/secrets/openweather.api_key", headers=JSON).status_code == 404
    )


def test_backup_restore_round_trip(make_boot: Callable[..., BootConfig], tmp_path: Any) -> None:
    with running(make_boot()) as client:
        client.put(
            "/api/display/settings",
            json={"width": 64, "height": 64, "brightness": 40, "rotation": 180},
        )
        client.put("/api/settings/general", json={"timezone": "Europe/Paris", "units": "imperial"})
        client.put(
            "/api/apps/clock/config", json={"config": {"color": "ice", "show_seconds": True}}
        )
        client.put("/api/apps/testpattern/enabled", json={"enabled": False})
        automation = {
            "playlists": [
                {
                    "id": "default",
                    "name": "Default",
                    "default_dwell_s": 15,
                    "items": [{"app": "clock", "duration_s": 60}],
                }
            ],
            "default": {"kind": "playlist", "playlist": "default"},
            "rules": [
                {
                    "id": "night",
                    "name": "Night",
                    "start": "23:00",
                    "end": "06:30",
                    "target": {"kind": "app", "app": "clock"},
                }
            ],
            "triggers": [{"id": "alerts", "name": "Alerts", "action": {"kind": "alert"}}],
            "night": {"enabled": True, "brightness": 10},
        }
        assert client.put("/api/automation", json=automation).status_code == 200
        client.put("/api/settings/secrets/token", json={"value": "never-exported"})
        response = client.get("/api/settings/backup")
        assert response.status_code == 200
        assert response.headers["content-disposition"].startswith(
            'attachment; filename="pixelhub-backup-20261128-214738.json"'
        )
        backup = response.json()
        assert backup["format"] == "pixelhub-backup"
        assert backup["apps"]["clock"] == {
            "enabled": True,
            "config": {"color": "#78c8ff", "show_seconds": True},
        }
        assert "never-exported" not in response.text
        assert "password" not in response.text
        frame_before = client.get("/api/display/frame.png").content

    with running(make_boot(data_dir=tmp_path / "fresh")) as fresh:
        backup["apps"]["someplugin"] = {"enabled": True, "config": {"x": 1}}
        backup["automation"]["playlists"][0]["items"].append({"app": "someplugin"})
        result = fresh.post("/api/settings/restore", json=backup)
        assert result.status_code == 200, result.text
        assert result.json() == {
            "restored_apps": [
                "aircraft",
                "airport_board",
                "animations",
                "clock",
                "countdown",
                "f1",
                "feed",
                "hf-conditions",
                "message",
                "metar",
                "satellites",
                "sun_moon",
                "testpattern",
                "tfl",
                "tiles",
                "timers",
                "uk_rail",
                "weather",
                "world_clocks",
            ],
            "skipped_apps": ["someplugin"],
        }
        assert fresh.get("/api/display/settings").json()["rotation"] == 180
        assert fresh.get("/api/settings/general").json()["units"] == "imperial"
        assert fresh.get("/api/apps/testpattern").json()["enabled"] is False
        restored = fresh.get("/api/automation").json()["settings"]
        assert restored["playlists"][0]["items"] == [{"app": "clock", "duration_s": 60}]
        assert restored["rules"][0]["id"] == "night"
        assert restored["triggers"][0]["action"] == {"kind": "alert"}
        assert restored["night"]["brightness"] == 10
        image = Image.open(io.BytesIO(fresh.get("/api/display/frame.png").content))
        assert image.size == (64, 64)
        assert fresh.get("/api/display/frame.png").content == frame_before
        again = fresh.get("/api/settings/backup").json()
        assert again["apps"] == {k: v for k, v in backup["apps"].items() if k != "someplugin"}


def test_restore_validates_everything_first(client: TestClient) -> None:
    backup = client.get("/api/settings/backup").json()
    broken = json.loads(json.dumps(backup))
    broken["apps"]["clock"]["config"] = {"color": "plaid"}
    broken["display"]["brightness"] = 50
    response = client.post("/api/settings/restore", json=broken)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "apps", "clock", "config", "color"]
    assert client.get("/api/display/settings").json()["brightness"] == 100  # nothing applied

    mutations: list[tuple[tuple[str, ...], dict[str, Any]]] = [
        ((), {"format": "something-else"}),
        ((), {"version": 4}),
        (("automation",), {"rules": [{"id": "x"}]}),
        ((), {"extra": True}),
        (("display",), {"width": 9999}),
        (("apps",), {"../../etc": {"enabled": True, "config": {}}}),
    ]
    for path, patch in mutations:
        candidate = json.loads(json.dumps(backup))
        target = candidate
        for key in path:
            target = target[key]
        target.update(patch)
        assert client.post("/api/settings/restore", json=candidate).status_code == 422
    tiny = json.loads(json.dumps(backup))
    tiny["display"].update(width=16, height=16)
    assert client.post("/api/settings/restore", json=tiny).status_code == 422


def test_restore_upgrades_a_version_1_backup(client: TestClient) -> None:
    """Backups from before Phase 5 carry one rotation playlist and a manual selection."""
    backup = client.get("/api/settings/backup").json()
    del backup["automation"]
    backup["version"] = 1
    backup["rotation"] = {
        "enabled": True,
        "default_dwell_s": 12,
        "items": [{"app": "clock", "duration_s": None}, {"app": "gone"}],
    }
    backup["selected"] = {"app": "weather"}
    assert client.post("/api/settings/restore", json=backup).status_code == 200
    settings = client.get("/api/automation").json()["settings"]
    assert settings["playlists"] == [
        {
            "id": "default",
            "name": "Default",
            "default_dwell_s": 12,
            "items": [{"app": "clock", "duration_s": None}],  # "gone" is not installed
        }
    ]
    assert settings["default"] == {"kind": "playlist", "playlist": "default"}
    assert client.get("/api/settings/backup").json()["version"] == 3


def test_restore_reports_automation_references_per_field(client: TestClient) -> None:
    backup = client.get("/api/settings/backup").json()
    backup["automation"]["default"] = {"kind": "playlist", "playlist": "missing"}
    response = client.post("/api/settings/restore", json=backup)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "automation", "default", "playlist"]
