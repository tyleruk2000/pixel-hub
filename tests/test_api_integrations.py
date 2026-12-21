"""Integrations API: auth on every route, MQTT settings with the bundled broker, the topic
inspector, custom sources with webhooks end to end, previews, Home Assistant settings."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import pytest

from tests.apiclient import hub_of, running, wait_for
from tests.integrations.mqtt_helpers import free_port

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig

JSON = {"content-type": "application/json"}
ROUTES = [
    ("GET", "/api/integrations/mqtt"),
    ("PUT", "/api/integrations/mqtt"),
    ("POST", "/api/integrations/mqtt/test"),
    ("POST", "/api/integrations/mqtt/broker/password"),
    ("GET", "/api/integrations/mqtt/inspector"),
    ("PUT", "/api/integrations/mqtt/inspector"),
    ("DELETE", "/api/integrations/mqtt/inspector"),
    ("GET", "/api/integrations/homeassistant"),
    ("PUT", "/api/integrations/homeassistant"),
    ("POST", "/api/integrations/homeassistant/test"),
    ("GET", "/api/integrations/homeassistant/entities"),
    ("GET", "/api/integrations/sources"),
    ("PUT", "/api/integrations/sources"),
    ("POST", "/api/integrations/sources/door/token"),
    ("POST", "/api/integrations/preview"),
    ("GET", "/api/integrations/presets"),
]


@pytest.fixture
def client(make_boot: Callable[..., BootConfig]) -> Iterator[TestClient]:
    with running(make_boot()) as test_client:
        yield test_client


def test_every_route_needs_a_session(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot(), logged_in=False) as anonymous:
        for method, path in ROUTES:
            response = anonymous.request(method, path, json={})
            assert response.status_code == 401, (method, path, response.text)


def test_writes_need_json_from_the_same_origin(client: TestClient) -> None:
    response = client.put("/api/integrations/sources", content=b"{}")
    assert response.status_code == 415
    response = client.put(
        "/api/integrations/sources", json={"sources": []}, headers={"origin": "http://evil.test"}
    )
    assert response.status_code == 403


def test_mqtt_defaults_and_validation(client: TestClient) -> None:
    body = client.get("/api/integrations/mqtt").json()
    assert body["settings"]["enabled"] is False
    assert body["settings"]["accept_commands"] is False
    assert body["settings"]["broker"]["enabled"] is False
    assert body["settings"]["broker"]["host"] == "127.0.0.1"
    assert body["status"]["state"] == "disabled"
    assert body["client_installed"] is True
    assert body["password_set"] is False
    bad = client.put("/api/integrations/mqtt", json={"enabled": True})
    assert bad.status_code == 422


def test_bundled_broker_and_client_connect_and_inspect(client: TestClient) -> None:
    port = free_port()
    settings = {
        "enabled": True,
        "use_bundled_broker": True,
        "broker": {"enabled": True, "port": port},
    }
    response = client.put("/api/integrations/mqtt", json=settings)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["broker"]["running"] is True
    assert body["broker_password_set"] is True
    hub = hub_of(client)
    assert hub.store.secret("mqtt.broker.password") not in response.text
    wait_for(lambda: hub.integrations.mqtt.connected, timeout=5)
    assert client.get("/api/integrations/mqtt").json()["status"]["state"] == "connected"
    test = client.post("/api/integrations/mqtt/test", json={"settings": settings}).json()
    assert test["ok"] is True, test
    bad_password = client.post(
        "/api/integrations/mqtt/test",
        json={
            "settings": {
                **settings,
                "use_bundled_broker": False,
                "host": "127.0.0.1",
                "port": port,
                "username": "pixelhub",
            },
            "password": "wrong",
        },
    ).json()
    assert bad_password["ok"] is False
    started = client.put("/api/integrations/mqtt/inspector", json={"pattern": "home/#"})
    assert started.status_code == 200
    assert (
        client.put("/api/integrations/mqtt/inspector", json={"pattern": "a/#/b"}).status_code == 422
    )

    def published() -> bool:  # the broker may register the subscription after a first publish
        hub.integrations.mqtt.publish("home/kitchen/temp", b'{"value": 21.5}')
        time.sleep(0.05)
        return bool(client.get("/api/integrations/mqtt/inspector").json()["messages"])

    wait_for(published, timeout=5)
    [message] = client.get("/api/integrations/mqtt/inspector").json()["messages"]
    assert message["topic"] == "home/kitchen/temp"
    assert message["payload"] == '{"value": 21.5}'
    preview = client.post(
        "/api/integrations/preview",
        json={
            "source": {"kind": "mqtt", "topic": "home/kitchen/temp"},
            "expression": "value | round",
        },
    ).json()
    assert (preview["ok"], preview["text"], preview["kind"]) == (True, "22", "number")
    password = client.post("/api/integrations/mqtt/broker/password", json={}).json()
    assert password["username"] == "pixelhub"
    assert len(password["password"]) >= 20
    assert client.delete("/api/integrations/mqtt/inspector", headers=JSON).status_code == 204
    off = client.put("/api/integrations/mqtt", json={"enabled": False}).json()
    assert off["broker"]["running"] is False
    assert off["status"]["state"] == "disabled"


def webhook_sources(**extra: Any) -> dict[str, Any]:
    return {"sources": [{"kind": "webhook", "id": "door", "name": "Front door", **extra}]}


def test_webhook_end_to_end(client: TestClient) -> None:
    saved = client.put("/api/integrations/sources", json=webhook_sources()).json()
    token = saved["new_tokens"]["door"]
    assert saved["sources"]["sources"][0]["token_hash"] == ""  # never sent to the browser
    assert saved["states"][0]["webhook_path"] == "/api/hooks/door"
    listing = client.get("/api/integrations/sources").json()
    assert listing["sources"] == saved["sources"]
    assert listing["new_tokens"] == {}
    assert token not in str(listing)

    # Saving again keeps the token; it is not shown again.
    again = client.put("/api/integrations/sources", json=webhook_sources(stale_after_s=60)).json()
    assert again["new_tokens"] == {}
    hooks = "/api/hooks/door"
    assert client.post(hooks, json={"open": True}).status_code == 403
    assert (
        client.post(hooks, json={"open": True}, headers={"x-pixelhub-token": "nope"}).status_code
        == 403
    )
    assert (
        client.post("/api/hooks/other", json={}, headers={"x-pixelhub-token": token}).status_code
        == 404
    )
    assert client.post("/api/hooks/BAD!", json={}).status_code == 422
    big = client.post(
        hooks,
        content=b"x" * 70_000,
        headers={"x-pixelhub-token": token, "content-type": "text/plain"},
    )
    assert big.status_code == 413
    xml = client.post(
        hooks,
        content=b"<x/>",
        headers={"x-pixelhub-token": token, "content-type": "application/xml"},
    )
    assert xml.status_code == 415
    ok = client.post(hooks, json={"open": True, "battery": 87}, headers={"x-pixelhub-token": token})
    assert ok.status_code == 202, ok.text
    by_query = client.post(
        f"{hooks}?token={token}", content=b"closed", headers={"content-type": "text/plain"}
    )
    assert by_query.status_code == 202
    preview = client.post(
        "/api/integrations/preview",
        json={"source": {"kind": "custom", "source": "door"}, "expression": "$ | upper"},
    ).json()
    assert preview["text"] == "CLOSED"
    statuses = [
        client.post(hooks, json={}, headers={"x-pixelhub-token": token}).status_code
        for _ in range(12)
    ]
    assert 429 in statuses
    limited = next(
        r
        for r in (
            client.post(hooks, json={}, headers={"x-pixelhub-token": token}) for _ in range(2)
        )
        if r.status_code == 429
    )
    assert int(limited.headers["retry-after"]) >= 1
    fresh = client.post("/api/integrations/sources/door/token", json={}).json()
    assert fresh["token"] != token
    assert client.post(hooks, json={}, headers={"x-pixelhub-token": token}).status_code == 403
    assert client.post("/api/integrations/sources/nope/token", json={}).status_code == 404


def test_webhook_raises_an_event(client: TestClient) -> None:
    saved = client.put(
        "/api/integrations/sources",
        json=webhook_sources(raise_event=True, event_title="message | upper"),
    ).json()
    token = saved["new_tokens"]["door"]
    client.post(
        "/api/hooks/door", json={"message": "Parcel delivered"}, headers={"x-pixelhub-token": token}
    )
    events = [e["message"] for e in client.get("/api/events").json()]
    assert any("webhook/hook.door: PARCEL DELIVERED" in m for m in events), events


def test_preview_errors(client: TestClient) -> None:
    bad = client.post(
        "/api/integrations/preview",
        json={"source": {"kind": "mqtt", "topic": "x"}, "expression": "value | nope"},
    )
    assert bad.status_code == 422
    assert "unknown filter" in bad.json()["detail"][0]["msg"]
    off = client.post(
        "/api/integrations/preview", json={"source": {"kind": "mqtt", "topic": "x"}}
    ).json()
    assert off == {**off, "ok": False, "error": "MQTT is off"}
    missing = client.post(
        "/api/integrations/preview", json={"source": {"kind": "custom", "source": "nope"}}
    ).json()
    assert missing["error"] == "no custom source 'nope'"
    wildcard = client.post(
        "/api/integrations/preview", json={"source": {"kind": "mqtt", "topic": "a/#"}}
    )
    assert wildcard.status_code == 422


def test_home_assistant_settings_keep_the_token_private(client: TestClient) -> None:
    body = client.get("/api/integrations/homeassistant").json()
    assert body["token_set"] is False
    assert body["status"]["state"] == "disabled"
    assert client.put("/api/integrations/homeassistant", json={"enabled": True}).status_code == 422
    test = client.post(
        "/api/integrations/homeassistant/test", json={"settings": {"url": "http://ha.local:8123"}}
    ).json()
    assert test == {
        "ok": False,
        "message": "store a long-lived access token first",
        "elapsed_ms": None,
    }
    client.put("/api/settings/secrets/homeassistant.token", json={"value": "SECRET-TOKEN"})
    saved = client.put(
        "/api/integrations/homeassistant", json={"enabled": False, "url": "http://ha.local:8123"}
    )
    assert saved.json()["token_set"] is True
    assert "SECRET-TOKEN" not in saved.text
    assert client.get("/api/integrations/homeassistant/entities").json() == []


def test_tiles_app_uses_sources(client: TestClient) -> None:
    saved = client.put("/api/integrations/sources", json=webhook_sources()).json()
    token = saved["new_tokens"]["door"]
    config = {
        "pages": [
            {
                "title": "Home",
                "tiles": [
                    {
                        "label": "Battery",
                        "source": {"kind": "custom", "source": "door"},
                        "expression": "battery",
                        "unit": "%",
                    }
                ],
            }
        ]
    }
    assert client.put("/api/apps/tiles/config", json={"config": config}).status_code == 200
    client.post("/api/hooks/door", json={"battery": 87}, headers={"x-pixelhub-token": token})
    frame = client.get("/api/display/frame.png?app=tiles")
    assert frame.status_code == 200
    providers = {p["id"]: p for p in client.get("/api/providers").json()["providers"]}
    webhook = providers["webhook"]
    assert "tiles" in webhook["apps"]
    [entry] = webhook["entries"]
    assert entry["key"] == "webhook(door, 3600)"
    assert entry["last_success"] is not None  # the tile read the delivery


def test_presets_use_the_victron_portal_id(client: TestClient) -> None:
    presets = {p["id"]: p for p in client.get("/api/integrations/presets").json()}
    assert set(presets) == {"energy-ha", "energy-victron", "climate-ha", "smart-home-ha"}
    victron = presets["energy-victron"]["page"]["tiles"]
    assert victron[0]["source"]["topic"] == "N/PORTAL_ID/system/0/Dc/Pv/Power"
    hub_of(client).integrations.mqtt_settings = hub_of(
        client
    ).integrations.mqtt_settings.model_copy(update={"victron_portal_id": "c0619ab1234"})
    again = {p["id"]: p for p in client.get("/api/integrations/presets").json()}
    assert again["energy-victron"]["page"]["tiles"][1]["source"]["topic"] == (
        "N/c0619ab1234/system/0/Dc/Battery/Soc"
    )
