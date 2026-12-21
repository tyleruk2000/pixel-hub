"""Backup version 4: integrations, discovery, network and HTTPS settings; what is never
exported; restores of version 1-3 backups that leave the newer sections alone."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tests.apiclient import running

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig

MQTT = {
    "enabled": True,
    "host": "broker.lan",
    "username": "display",
    "publish_state": True,
    "accept_commands": True,
}
HA = {"enabled": True, "url": "http://homeassistant.local:8123", "allow_private": True}
SOURCES = {
    "sources": [
        {
            "kind": "http",
            "id": "energy",
            "name": "Energy",
            "url": "http://192.168.1.5/api",
            "allow_private": True,
            "headers": [{"name": "Authorization", "secret": "energy.token", "prefix": "Bearer "}],
        },
        {"kind": "webhook", "id": "door", "name": "Door"},
    ]
}


def configure(client: TestClient) -> str:
    """Integrations with secrets set; returns the webhook token (shown once)."""
    assert client.put("/api/integrations/mqtt", json=MQTT).status_code == 200
    assert client.put("/api/integrations/homeassistant", json=HA).status_code == 200
    response = client.put("/api/integrations/sources", json=SOURCES)
    assert response.status_code == 200, response.text
    for name, value in (
        ("mqtt.password", "mqtt-secret-value"),
        ("homeassistant.token", "ha-secret-value"),
        ("energy.token", "energy-secret-value"),
    ):
        client.put(f"/api/settings/secrets/{name}", json={"value": value})
    client.put("/api/settings/discovery", json={"mdns": False})
    network = {"public_url": "http://pixelhub.local:8080", "flasher_url": ""}
    assert client.put("/api/settings/network", json=network).status_code == 200
    https = {"enabled": False, "port": 9443, "mode": "generated"}
    assert client.put("/api/settings/https", json=https).status_code == 200
    token: str = response.json()["new_tokens"]["door"]
    return token


def test_contents_lists_what_is_left_out(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        contents = client.get("/api/settings/backup/contents").json()
        assert contents["version"] == 4
        excluded = " ".join(contents["excluded"])
        for word in ("password", "credentials", "Webhook tokens", "Device tokens", "private keys"):
            assert word in excluded
        assert "push keys" in excluded
        assert "Sim Bridge tokens" in excluded
        assert any("MQTT" in line for line in contents["included"])
        assert any("plain header values" in line for line in contents["included"])


def test_integrations_round_trip_without_secrets(
    make_boot: Callable[..., BootConfig], tmp_path: Path
) -> None:
    with running(make_boot()) as client:
        token = configure(client)
        response = client.get("/api/settings/backup")
        backup: dict[str, Any] = response.json()
        text = response.text
    for secret in ("mqtt-secret-value", "ha-secret-value", "energy-secret-value", token):
        assert secret not in text
    assert backup["version"] == 4
    assert backup["mqtt"]["host"] == "broker.lan"
    assert backup["homeassistant"]["url"] == HA["url"]
    assert backup["network"]["public_url"] == "http://pixelhub.local:8080"
    assert backup["tls"]["port"] == 9443
    door = next(s for s in backup["custom_sources"]["sources"] if s["id"] == "door")
    assert door["token_hash"] == ""

    with running(make_boot(data_dir=tmp_path / "fresh")) as fresh:
        result = fresh.post("/api/settings/restore", json=backup)
        assert result.status_code == 200, result.text
        body = result.json()
        assert body["restored_sections"] == [
            "custom_sources",
            "discovery",
            "homeassistant",
            "mqtt",
            "network",
            "tls",
        ]
        assert body["unchanged_sections"] == []
        notes = " ".join(body["notes"])
        assert "Webhook 'Door' needs a new token" in notes
        assert "MQTT broker password" in notes
        assert "Home Assistant token" in notes
        assert "energy.token" in notes
        assert fresh.get("/api/integrations/mqtt").json()["settings"]["host"] == "broker.lan"
        network = fresh.get("/api/settings/network").json()
        assert network["address"] == {
            "url": "http://pixelhub.local:8080",
            "source": "setting",
            "container": network["address"]["container"],
        }
        assert fresh.get("/api/settings/https").json()["settings"]["port"] == 9443
        # The restored webhook accepts nothing until a new token is made.
        assert fresh.post("/api/hooks/door", json={"x": 1}).status_code == 404


def test_restoring_on_the_same_install_keeps_webhook_tokens(
    make_boot: Callable[..., BootConfig],
) -> None:
    with running(make_boot()) as client:
        token = configure(client)
        backup = client.get("/api/settings/backup").json()
        result = client.post("/api/settings/restore", json=backup).json()
        assert not any("Webhook" in note for note in result["notes"])
        delivered = client.post(
            "/api/hooks/door", json={"x": 1}, headers={"X-PixelHub-Token": token}
        )
        assert delivered.status_code == 202


def test_older_backups_leave_newer_sections_alone(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        configure(client)
        backup = client.get("/api/settings/backup").json()
        for version in (3, 2):
            old = {
                k: v
                for k, v in backup.items()
                if k
                not in {"mqtt", "homeassistant", "custom_sources", "discovery", "network", "tls"}
            }
            old["version"] = version
            if version == 2:
                old.pop("targets")
                old.pop("main_target")
            result = client.post("/api/settings/restore", json=old)
            assert result.status_code == 200, result.text
            assert result.json()["restored_sections"] == []
            assert len(result.json()["unchanged_sections"]) == 6
            assert client.get("/api/integrations/mqtt").json()["settings"]["host"] == "broker.lan"
            network = client.get("/api/settings/network").json()["settings"]
            assert network["public_url"] == "http://pixelhub.local:8080"


def test_invalid_integration_sections_are_rejected_before_anything_changes(
    make_boot: Callable[..., BootConfig],
) -> None:
    with running(make_boot()) as client:
        backup = client.get("/api/settings/backup").json()
        broken = {**backup, "mqtt": {**backup["mqtt"], "enabled": True, "host": ""}}
        broken["display"] = {**backup["display"], "brightness": 7}
        assert client.post("/api/settings/restore", json=broken).status_code == 422
        bad_url = {**backup, "network": {"public_url": "ftp://x", "flasher_url": ""}}
        assert client.post("/api/settings/restore", json=bad_url).status_code == 422
        assert client.get("/api/display/settings").json()["brightness"] == 100
