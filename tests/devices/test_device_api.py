"""The device API: auth scope, limits, malformed input, config, pull details, push edges."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

from pixelhub.apps import BUILTIN_APPS
from pixelhub.devices.protocol import SUBPROTOCOL
from pixelhub.devices.virtual import PushSession, VirtualDevice
from tests.apiclient import hub_of, running, wait_for
from tests.devicekit import (
    CounterApp,
    Transport,
    caps,
    close_code,
    connect,
    device_http,
    pair,
    ws_headers,
)
from tests.protocol.test_vectors import SCHEMAS, validate

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig

BASE = "/api/device/v1"
JSON = {"Content-Type": "application/json"}


@pytest.fixture
def client(make_boot: Callable[..., BootConfig]) -> Iterator[TestClient]:
    CounterApp.count = 0
    CounterApp.inputs = []
    with running(make_boot(), builtins=(*BUILTIN_APPS, CounterApp)) as test_client:
        yield test_client


def schema(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((SCHEMAS / f"{name}.json").read_text())
    return loaded


def error_of(response: Any) -> str:
    body = response.json()
    validate(body, schema("error"))
    code: str = body["code"]
    return code


def test_info_is_public_and_valid(client: TestClient) -> None:
    info = device_http(client).get(f"{BASE}/info").json()
    validate(info, schema("info"))
    assert info["protocol_versions"] == [1]


def test_device_token_works_only_for_its_own_endpoints(client: TestClient) -> None:
    device, _ = pair(client, "eink-792x272")
    http = device_http(client)
    token = {"Authorization": f"Bearer {device.pairing.token}"}  # type: ignore[union-attr]
    assert http.get(f"{BASE}/config", headers=token).status_code == 200
    for path in ("/api/apps", "/api/targets", "/api/settings/backup", "/api/devices/pending"):
        assert http.get(path, headers=token).status_code == 401
    assert (
        http.post(
            "/api/devices/approve", headers=token, json={"code": "AAAAAA", "name": "x"}
        ).status_code
        == 401
    )
    jar = dict(client.cookies)
    client.cookies.clear()  # a device has no session cookie
    try:
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect("/ws/events", headers=token) as ws,
        ):
            ws.receive_json()
    finally:
        client.cookies.update(jar)


def test_session_cookie_does_not_authenticate_devices(client: TestClient) -> None:
    # ``client`` carries the admin session cookie: still 401 without a device token.
    response = client.get(f"{BASE}/config")
    assert (response.status_code, error_of(response)) == (401, "auth_required")
    wrong = client.get(f"{BASE}/frame", headers={"Authorization": "Bearer phd1_nope"})
    assert error_of(wrong) == "token_unknown"


def test_one_device_cannot_reach_another(client: TestClient) -> None:
    paper, paper_id = pair(client, "eink-792x272", "Paper")
    lcd, _ = pair(client, "lcd-800x480", "Screen")
    lcd.fetch_config()
    paper.fetch_config()
    assert lcd.config is not None
    assert lcd.config["name"] == "Screen"
    assert paper.config is not None
    assert paper.config["name"] == "Paper"
    frame = device_http(client).get(
        f"{BASE}/frame",
        headers={"Authorization": f"Bearer {lcd.pairing.token}"},  # type: ignore[union-attr]
    )
    assert (frame.headers["X-PixelHub-Width"], frame.headers["X-PixelHub-Format"]) == (
        "800",
        "RGB565",
    )
    # The device API has no way to name another device: ids in paths do not exist.
    assert device_http(client).get(f"{BASE}/frame/{paper_id}").status_code == 404


def test_config_document_etag_and_version(client: TestClient) -> None:
    device, target_id = pair(client, "eink-792x272")
    http = device_http(client)
    headers = ws_headers(device)
    first = http.get(f"{BASE}/config", headers=headers)
    document = first.json()
    validate(document, schema("config"))
    assert first.headers["ETag"] == f'"c{document["config_version"]}"'
    assert document["full_refresh_every"] == 20
    assert document["brightness"] is None
    assert document["time"]["timezone"] is not None
    again = http.get(f"{BASE}/config", headers={**headers, "If-None-Match": first.headers["ETag"]})
    assert again.status_code == 304
    client.put(
        f"/api/targets/{target_id}",
        json={"name": "Renamed", "settings": {"refresh_interval_s": 600}},
    )
    changed = http.get(
        f"{BASE}/config", headers={**headers, "If-None-Match": first.headers["ETag"]}
    )
    assert changed.status_code == 200
    assert changed.json()["config_version"] == document["config_version"] + 1
    assert changed.json()["poll_interval_s"] == 600
    frame = http.get(f"{BASE}/frame", headers=headers)
    assert frame.headers["X-PixelHub-Config-Version"] == str(document["config_version"] + 1)


def test_frame_headers_range_and_crc(client: TestClient) -> None:
    device, _ = pair(client, "lcd-800x480")
    http = device_http(client)
    headers = ws_headers(device)
    full = http.get(f"{BASE}/frame", headers=headers)
    h = full.headers
    assert int(h["Content-Length"]) == len(full.content)
    assert h["X-PixelHub-Stride"] == "1600"
    assert h["X-PixelHub-Uncompressed-Length"] == "768000"
    assert "content-encoding" not in h
    partial = http.get(
        f"{BASE}/frame", headers={**headers, "Range": "bytes=10-", "If-Range": h["ETag"]}
    )
    assert partial.status_code == 206
    assert partial.content == full.content[10:]
    assert (
        partial.headers["Content-Range"] == f"bytes 10-{len(full.content) - 1}/{len(full.content)}"
    )
    stale = http.get(
        f"{BASE}/frame", headers={**headers, "Range": "bytes=10-", "If-Range": '"f-0"'}
    )
    assert stale.status_code == 200
    assert stale.content == full.content


@pytest.mark.parametrize(
    "case",
    [
        (b"{}", "text/plain", 415, "unsupported_media_type"),
        (b"{" * 2000, "application/json", 400, "bad_json"),
        (b"[" * 9 + b"]" * 9, "application/json", 400, "bad_json"),
        (b"x" * 9000, "application/json", 413, "too_large"),
        (b'{"capabilities": {"id": "x"}}', "application/json", 422, "bad_capabilities"),
        (b"\xff\xfe", "application/json", 400, "bad_json"),
        (b"[]", "application/json", 400, "bad_json"),
    ],
)
def test_malformed_registrations(client: TestClient, case: tuple[bytes, str, int, str]) -> None:
    body, content_type, status, code = case
    response = device_http(client).post(
        f"{BASE}/register", content=body, headers={"Content-Type": content_type}
    )
    assert (response.status_code, error_of(response)) == (status, code)


def test_control_characters_and_bad_status_and_input(client: TestClient) -> None:
    device, _ = pair(client, "eink-792x272")
    http = device_http(client)
    headers = {**ws_headers(device), "Content-Type": "application/json"}
    status = device.status_document()
    status["firmware_version"] = "0.1.0\u0007"
    bad = http.post(f"{BASE}/status", content=json.dumps(status), headers=headers)
    assert (bad.status_code, error_of(bad)) == (400, "bad_json")
    status = device.status_document()
    status["rssi_dbm"] = 5
    assert error_of(http.post(f"{BASE}/status", json=status, headers=headers)) == "bad_status"
    status = device.status_document("sneezed")  # unknown wake reasons count as "other"
    assert http.post(f"{BASE}/status", json=status, headers=headers).status_code == 204
    big = http.post(f"{BASE}/status", content=b" " * 5000, headers=headers)
    assert error_of(big) == "too_large"
    assert error_of(http.post(f"{BASE}/input", json={"events": []}, headers=headers)) == "bad_input"
    unknown = {"events": [{"kind": "smell", "t_ms": 1}]}
    assert http.post(f"{BASE}/input", json=unknown, headers=headers).status_code == 204
    wrong = {"events": [{"kind": "tap", "x": "1", "y": 2, "t_ms": 3}]}
    assert error_of(http.post(f"{BASE}/input", json=wrong, headers=headers)) == "bad_input"


def test_capabilities_unknown_enum_values_are_dropped(client: TestClient) -> None:
    document = caps("lcd-800x480").model_dump(mode="json")
    document["pixel_formats"] = ["RGB565", "HOLOGRAM"]
    document["compression"] = ["none", "zstd"]
    document["future_field"] = {"anything": True}
    response = device_http(client).post(f"{BASE}/register", json={"capabilities": document})
    assert response.status_code == 201
    validate(response.json(), schema("register-response"))
    document["compression"] = ["rle"]
    missing_none = device_http(client).post(f"{BASE}/register", json={"capabilities": document})
    assert error_of(missing_none) == "bad_capabilities"
    document["compression"] = ["none"]
    document["pixel_formats"] = ["HOLOGRAM"]
    assert (
        error_of(device_http(client).post(f"{BASE}/register", json={"capabilities": document}))
        == "bad_capabilities"
    )


def test_registration_rate_limit_and_pending_caps(client: TestClient) -> None:
    http = device_http(client)
    document = {"capabilities": caps("eink-792x272").model_dump(mode="json")}
    codes = []
    for _ in range(4):
        response = http.post(f"{BASE}/register", json=document)
        assert response.status_code == 201
        codes.append(response.json()["code"])
    assert len(set(codes)) == 4
    capped = http.post(f"{BASE}/register", json=document)
    assert (capped.status_code, error_of(capped)) == (429, "pending_limit")
    assert int(capped.headers["Retry-After"]) >= 1
    for _ in range(2):
        http.post(f"{BASE}/register", json=document)
    limited = http.post(f"{BASE}/register", json=document)
    assert (limited.status_code, error_of(limited)) == (429, "rate_limited")
    assert limited.json()["retry_after_s"] >= 1


def test_pairing_poll_secret_reject_and_expiry(client: TestClient) -> None:
    device = VirtualDevice(device_http(client), caps("eink-792x272"))
    registration = device.register()
    http = device_http(client)
    url = f"{BASE}/pairing/{registration['pairing_id']}"
    wrong = http.get(url, headers={"Authorization": "Bearer nope"})
    assert error_of(wrong) == "bad_secret"
    pending = http.get(url, headers={"Authorization": f"Bearer {registration['poll_secret']}"})
    validate(pending.json(), schema("pairing-status"))
    too_fast = http.get(url, headers={"Authorization": f"Bearer {registration['poll_secret']}"})
    assert error_of(too_fast) == "rate_limited"
    assert (
        client.delete(
            f"/api/devices/pending/{registration['pairing_id']}", headers=JSON
        ).status_code
        == 204
    )
    entry = hub_of(client).devices.pairing.entry(registration["pairing_id"])
    assert entry is not None
    entry.last_poll = None
    rejected = http.get(url, headers={"Authorization": f"Bearer {registration['poll_secret']}"})
    assert (rejected.status_code, error_of(rejected)) == (403, "pairing_rejected")
    gone = http.get(f"{BASE}/pairing/pr_unknown", headers={"Authorization": "Bearer x"})
    assert error_of(gone) == "pairing_expired"


def test_per_device_rate_limits(client: TestClient) -> None:
    device, _ = pair(client, "eink-792x272")
    http = device_http(client)
    headers = ws_headers(device)
    statuses = [http.get(f"{BASE}/config", headers=headers).status_code for _ in range(13)]
    assert statuses[:12] == [200] * 12
    assert statuses[12] == 429


def test_unpair_deletes_the_token(client: TestClient) -> None:
    device, target_id = pair(client, "eink-792x272")
    device.unpair()
    assert device.pairing is None
    assert client.get(f"/api/targets/{target_id}").json()["status"] == "revoked"


def test_input_reaches_the_app_and_playlists(client: TestClient) -> None:
    device, target_id = pair(client, "lcd-800x480")
    client.put(
        f"/api/targets/{target_id}",
        json={"name": "Desk", "assignment": {"kind": "app", "app": "counter"}},
    )
    runtime = hub_of(client).targets.get(target_id)
    assert runtime is not None
    wait_for(lambda: runtime.app == "counter")
    events = [
        {"kind": "tap", "x": 10, "y": 20, "t_ms": 1},
        {
            "kind": "swipe",
            "direction": "left",
            "x": 700,
            "y": 200,
            "x_end": 100,
            "y_end": 210,
            "t_ms": 2,
        },
        {"kind": "button", "button": "down", "action": "press", "t_ms": 3},
        {"kind": "button", "button": "down", "action": "release", "t_ms": 4},
    ]
    assert device.send_input(events) == 204
    assert [(e.action, e.x, e.y) for e in CounterApp.inputs] == [
        ("select", 10, 20),
        ("next", None, None),
        ("next", None, None),
    ]

    automation = client.get("/api/automation").json()["settings"]
    automation["playlists"].append(
        {
            "id": "pair",
            "name": "Pair",
            "default_dwell_s": 600,
            "items": [{"app": "counter"}, {"app": "clock"}],
        }
    )
    assert client.put("/api/automation", json=automation).status_code == 200
    client.put(
        f"/api/targets/{target_id}",
        json={"name": "Desk", "assignment": {"kind": "playlist", "playlist": "pair"}},
    )
    wait_for(lambda: runtime.app == "counter")
    before = len(CounterApp.inputs)
    swipe = {
        "kind": "swipe",
        "direction": "left",
        "x": 700,
        "y": 200,
        "x_end": 100,
        "y_end": 200,
        "t_ms": 5,
    }
    device.send_input([swipe])
    wait_for(lambda: runtime.app == "clock")  # built in: a swipe steps the playlist
    assert len(CounterApp.inputs) == before
    device.send_input([{**swipe, "direction": "right", "x": 100, "x_end": 700}])
    wait_for(lambda: runtime.app == "counter")


def test_input_is_ignored_when_turned_off(client: TestClient) -> None:
    device, target_id = pair(client, "lcd-800x480")
    client.put(
        f"/api/targets/{target_id}",
        json={
            "name": "Desk",
            "settings": {"accept_input": False},
            "assignment": {"kind": "app", "app": "counter"},
        },
    )
    device.send_input([{"kind": "action", "name": "next", "t_ms": 1}])
    assert CounterApp.inputs == []


def test_upgrade_refusals(client: TestClient) -> None:
    paper, _ = pair(client, "eink-792x272")
    lcd, _ = pair(client, "lcd-800x480")
    cases = [
        ({}, [SUBPROTOCOL], 401, "auth_required"),
        ({"Authorization": "Bearer phd1_x"}, [SUBPROTOCOL], 401, "token_unknown"),
        (ws_headers(lcd), ["something.else"], 400, "bad_subprotocol"),
        (ws_headers(paper), [SUBPROTOCOL], 409, "wrong_mode"),
    ]
    for headers, protocols, status, code in cases:
        with (
            pytest.raises(WebSocketDenialResponse) as denied,
            client.websocket_connect(f"{BASE}/ws", headers=headers, subprotocols=protocols),
        ):
            pass
        assert denied.value.status_code == status
        assert json.loads(denied.value.content)["code"] == code
    assert lcd.pairing is not None
    query = f"{BASE}/ws?token={lcd.pairing.token}"
    with (
        pytest.raises(WebSocketDenialResponse),
        client.websocket_connect(query, subprotocols=[SUBPROTOCOL]),
    ):
        pass  # never in the query string


def test_bad_hello_and_binary_from_device_close_4000(client: TestClient) -> None:
    device, _ = pair(client, "lcd-800x480")
    with connect(client, device) as ws:
        ws.send_text(json.dumps({"type": "hello", "protocol": 2}))
        error = json.loads(ws.receive_text())
        validate(error, schema("ws-error"))
        assert ws.receive()["code"] == 4000
    with connect(client, device) as ws:
        session = PushSession(device, Transport(ws))
        session.hello()
        session.next_frame()
        ws.send_bytes(b"PXHF")
        assert close_code(Transport(ws)) == 4000


def test_newer_connection_replaces_the_older(client: TestClient) -> None:
    device, _ = pair(client, "lcd-800x480")
    with connect(client, device) as first:
        PushSession(device, Transport(first)).hello()
        with connect(client, device) as second:
            session = PushSession(device, Transport(second))
            session.hello()
            assert close_code(Transport(first)) == 4003
            assert session.next_frame().result == "shown"


def test_push_welcome_config_and_commands(client: TestClient) -> None:
    device, target_id = pair(client, "lcd-800x480")
    with connect(client, device) as ws:
        transport = Transport(ws)
        session = PushSession(device, transport)
        session.hello(window=3, max_message_bytes=2048)
        validate(session.welcome, schema("ws-welcome"))
        assert (session.welcome["credits"], session.welcome["max_message_bytes"]) == (3, 2048)
        session.next_frame()
        assert device.config is not None  # the config message came before the keyframe
        validate({"type": "config", "config": device.config}, schema("ws-config"))
        response = client.post(
            f"/api/targets/{target_id}/commands", json={"command": "set_brightness", "value": 40}
        )
        assert response.status_code == 200
        command = transport.receive_json()
        validate(command, schema("ws-command"))
        transport.send_text(
            json.dumps({"type": "command_result", "id": command["id"], "result": "ok"})
        )
        transport.send_text(json.dumps({"type": "status", "status": device.status_document()}))
        transport.send_text(json.dumps({"type": "mystery"}))  # ignored
        diagnostics = client.get(f"/api/targets/{target_id}/diagnostics")
        wait_for(
            lambda: bool(client.get(f"/api/targets/{target_id}/diagnostics").json()["statuses"])
        )
        assert diagnostics.status_code == 200
        assert client.get(f"/api/targets/{target_id}").json()["status"] == "online"


def test_boot_capabilities_refresh_scoped_validated_and_persistent(
    make_boot: Callable[..., BootConfig],
) -> None:
    boot = make_boot()
    path = f"{BASE}/capabilities"
    with running(boot) as client:
        device, target_id = pair(client, "lcd-800x480")
        http = device.http
        headers = ws_headers(device)
        before = device.fetch_config()
        updated = {
            **device.caps_document,
            "touch": None,
            "firmware_version": "1.2.3",
            "brightness_control": False,
        }
        body = {"capabilities": updated}
        assert http.post(path, json=body).status_code == 401
        assert http.post(path, headers=headers, json={}).status_code == 422
        for change in ({"id": "different"}, {"native_width": 900}):
            conflict = http.post(path, headers=headers, json={"capabilities": updated | change})
            assert conflict.status_code == 409
        incompatible = {**updated, "transport": {**updated["transport"], "protocol_versions": [2]}}
        assert (
            http.post(path, headers=headers, json={"capabilities": incompatible}).status_code == 422
        )
        accepted = http.post(path, headers=headers, json=body)
        assert accepted.status_code == 204
        after = device.fetch_config()
        assert after["brightness"] is None
        assert after["config_version"] > before["config_version"]
        assert http.post(path, headers=headers, json=body).status_code == 204
        assert device.fetch_config() == after
        assert http.post(path, headers=headers, json=body).status_code == 429
    with running(boot) as fresh:
        stored = fresh.get(f"/api/targets/{target_id}").json()
        assert stored["capabilities"]["firmware_version"] == "1.2.3"
        assert stored["capabilities"]["touch"] is None
        assert stored["name"] == "Test display"


def test_no_capability_renegotiation_during_active_push(client: TestClient) -> None:
    device, _ = pair(client, "lcd-800x480")
    with connect(client, device) as ws:
        session = PushSession(device, Transport(ws))
        session.hello()
        changed = {**device.caps_document, "firmware_version": "1.2.3"}
        response = device.http.post(
            f"{BASE}/capabilities", headers=ws_headers(device), json={"capabilities": changed}
        )
        assert response.status_code == 409
        assert error_of(response) == "device_busy"


def test_server_drives_night_off_and_wakes_following_displays(client: TestClient) -> None:
    device, _ = pair(client, "lcd-800x480")
    assert device.fetch_config()["brightness"] == 100
    settings = client.get("/api/automation").json()["settings"]
    night = {"enabled": True, "start": "21:00", "end": "06:00", "brightness": 0}
    with connect(client, device) as ws:
        transport = Transport(ws)
        session = PushSession(device, transport)
        session.hello()
        session.ack(session.next_frame())
        for enabled, value in [(True, 0), (False, 100)]:
            settings["night"] = night | {"enabled": enabled}
            assert client.put("/api/automation", json=settings).is_success
            for _ in range(6):
                packet = transport.receive()
                if isinstance(packet, str) and json.loads(packet)["type"] == "config":
                    assert json.loads(packet)["config"]["brightness"] == value
                    break
            else:
                pytest.fail("no brightness configuration reached the push stream")
            assert device.fetch_config()["brightness"] == value
