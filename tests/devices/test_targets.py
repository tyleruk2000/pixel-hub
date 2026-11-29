"""Display targets: migration, management API, assignments, previews, backup, events."""

from __future__ import annotations

import io
import json
import sqlite3
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest
from PIL import Image

from pixelhub.apps import BUILTIN_APPS
from pixelhub.devices.virtual import VirtualDevice
from pixelhub.store import MIGRATIONS, Store
from pixelhub.store.database import connect, prepare_data_dir, schema_version
from tests.apiclient import hub_of, running, wait_for
from tests.devicekit import CounterApp, caps, device_http, pair
from tests.fakes import FakeClock

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig

JSON = {"Content-Type": "application/json"}


@pytest.fixture
def client(make_boot: Callable[..., BootConfig]) -> Iterator[TestClient]:
    CounterApp.count = 0
    CounterApp.inputs = []
    with running(make_boot(), builtins=(*BUILTIN_APPS, CounterApp)) as test_client:
        yield test_client


def add_virtual(client: TestClient, profile: str, name: str | None = None) -> dict[str, Any]:
    response = client.post("/api/targets/virtual", json={"profile": profile, "name": name})
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


# -- migration ---------------------------------------------------------------------------


def test_existing_install_keeps_its_display_as_the_main_target(
    make_boot: Callable[..., BootConfig],
) -> None:
    boot = make_boot()
    db = prepare_data_dir(boot.data_dir)
    conn = connect(db, MIGRATIONS[:2])  # a database from before display targets
    display = {"width": 64, "height": 32, "brightness": 40, "rotation": 180}
    conn.execute("INSERT INTO settings VALUES ('display', ?)", (json.dumps(display),))
    automation = {"playlists": [{"id": "default", "name": "Default", "items": [{"app": "clock"}]}],
                  "default": {"kind": "playlist", "playlist": "default"}}  # fmt: skip
    conn.execute("INSERT INTO settings VALUES ('automation', ?)", (json.dumps(automation),))
    conn.close()
    with running(boot) as client:
        targets = client.get("/api/targets").json()
        assert len(targets) == 1
        main = targets[0]
        assert (main["id"], main["kind"], main["name"]) == ("main", "main", "Main display")
        assert (main["capabilities"]["native_width"], main["capabilities"]["native_height"]) == (
            64,
            32,
        )
        assert main["settings"]["orientation"] == 180
        assert main["settings"]["brightness"] == 40
        assert main["assignment"] == {"kind": "schedule"}
        assert client.get("/api/display/settings").json() == display
        assert client.get("/api/automation").json()["settings"]["default"]["playlist"] == "default"
    store = Store.open(boot.data_dir)
    try:
        assert store.targets() == []
    finally:
        store.close()
    check = sqlite3.connect(db)
    assert schema_version(check) == len(MIGRATIONS)
    check.close()


# -- management --------------------------------------------------------------------------


def test_virtual_targets_follow_main_and_preview_in_their_format(client: TestClient) -> None:
    paper = add_virtual(client, "eink-792x272", "Hall paper")
    assert paper["status"] == "online"
    assert paper["app"] in (None, "clock")
    assert paper["effective"]["pixel_format"] == "MONO1"
    assert paper["effective"]["render_profile"] == "eink"
    assert "clock" in paper["recommended"]
    runtime = hub_of(client).targets.get(paper["id"])
    assert runtime is not None
    wait_for(lambda: runtime.latest is not None)
    png = client.get(f"/api/targets/{paper['id']}/frame.png")
    image = Image.open(io.BytesIO(png.content)).convert("RGB")
    assert image.size == (792, 272)
    assert {c for _, c in image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
    listed = [t["id"] for t in client.get("/api/targets").json()]
    assert listed == ["main", paper["id"]]


def test_update_validation_and_assignments(client: TestClient) -> None:
    lcd = add_virtual(client, "lcd-800x480")
    url = f"/api/targets/{lcd['id']}"
    bad = client.put(
        url,
        json={
            "name": "x",
            "settings": {"orientation": 0, "pixel_format": "MONO1"},
            "assignment": {"kind": "playlist", "playlist": "nope"},
        },
    )
    assert bad.status_code == 422
    locs = [e["loc"] for e in bad.json()["detail"]]
    assert ["body", "settings", "pixel_format"] in locs
    assert ["body", "assignment", "playlist"] in locs
    ok = client.put(
        url,
        json={"name": "Desk", "group": "Office", "assignment": {"kind": "app", "app": "counter"}},
    )
    assert ok.status_code == 200
    assert (ok.json()["name"], ok.json()["group"]) == ("Desk", "Office")
    runtime = hub_of(client).targets.get(lcd["id"])
    assert runtime is not None
    wait_for(lambda: runtime.app == "counter")
    portrait = client.put(url, json={"name": "Desk", "settings": {"orientation": 90}})
    assert portrait.json()["effective"]["logical_width"] == 480
    wait_for(lambda: runtime.latest is not None and runtime.latest.width == 480)


def test_main_target_rename_and_protection(client: TestClient) -> None:
    renamed = client.put("/api/targets/main", json={"name": "Lounge matrix", "group": "Lounge"})
    assert renamed.json()["name"] == "Lounge matrix"
    assert client.delete("/api/targets/main", headers=JSON).status_code == 409
    assert client.get("/api/targets/nope").status_code == 404
    assert client.post("/api/targets/virtual", json={"profile": "tv-9x9"}).status_code == 422


def test_test_pattern_on_one_target_then_back(make_boot: Callable[..., BootConfig]) -> None:
    clock = FakeClock()
    with running(make_boot(), clock=clock) as client:
        lcd = add_virtual(client, "lcd-800x480")
        runtime = hub_of(client).targets.get(lcd["id"])
        assert runtime is not None
        wait_for(lambda: runtime.app == "clock")
        assert (
            client.post(
                f"/api/targets/{lcd['id']}/test-pattern", json={"duration_s": 10}
            ).status_code
            == 200
        )
        wait_for(lambda: runtime.app == "testpattern")
        assert hub_of(client).display.value.app == "clock"  # the main display is untouched
        client.portal.call(clock.advance, 11)  # type: ignore[union-attr]
        wait_for(lambda: runtime.app == "clock")


def test_follow_main_switches_with_the_scheduler(client: TestClient) -> None:
    paper = add_virtual(client, "eink-792x272")
    runtime = hub_of(client).targets.get(paper["id"])
    assert runtime is not None
    wait_for(lambda: runtime.app == "clock")
    assert client.post("/api/display/active", json={"app": "counter"}).status_code == 200
    wait_for(lambda: runtime.app == "counter")
    assert hub_of(client).display.value.app == "counter"


def test_operator_input_from_the_emulator(client: TestClient) -> None:
    lcd = add_virtual(client, "lcd-800x480")
    client.put(
        f"/api/targets/{lcd['id']}",
        json={"name": "x", "assignment": {"kind": "app", "app": "counter"}},
    )
    runtime = hub_of(client).targets.get(lcd["id"])
    assert runtime is not None
    wait_for(lambda: runtime.app == "counter")
    response = client.post(
        f"/api/targets/{lcd['id']}/input",
        json={"events": [{"kind": "tap", "x": 5, "y": 6}, {"kind": "swipe", "direction": "left"}]},
    )
    assert response.status_code == 200
    assert [(e.action, e.x) for e in CounterApp.inputs] == [("select", 5), ("next", None)]
    jar = dict(client.cookies)
    client.cookies.clear()
    try:
        anonymous = client.post(
            f"/api/targets/{lcd['id']}/input", json={"events": [{"kind": "tap", "x": 1, "y": 1}]}
        )
        assert anonymous.status_code == 401
    finally:
        client.cookies.update(jar)


def test_delete_virtual_and_device(client: TestClient) -> None:
    lcd = add_virtual(client, "lcd-800x480")
    assert client.delete(f"/api/targets/{lcd['id']}", headers=JSON).status_code == 204
    device, target_id = pair(client, "eink-792x272")
    assert client.delete(f"/api/targets/{target_id}", headers=JSON).status_code == 204
    assert (
        device.http.get(
            "/api/device/v1/config",
            headers={"Authorization": f"Bearer {device.pairing.token}"},  # type: ignore[union-attr]
        ).json()["code"]
        == "token_revoked"
    )
    assert [t["id"] for t in client.get("/api/targets").json()] == ["main"]


def test_replace_moves_settings_to_a_new_pairing(client: TestClient) -> None:
    old, old_id = pair(client, "eink-792x272", "Kitchen")
    client.put(
        f"/api/targets/{old_id}",
        json={"name": "Kitchen", "group": "Ground", "settings": {"refresh_interval_s": 900}},
    )
    fresh = VirtualDevice(device_http(client), caps("eink-792x272"))
    registration = fresh.register()
    approved = client.post(
        "/api/devices/approve",
        json={"code": registration["code"], "name": "Kitchen", "replace": old_id},
    ).json()
    assert approved["settings"]["refresh_interval_s"] == 900
    assert approved["group"] == "Ground"
    assert [t["id"] for t in client.get("/api/targets").json()] == ["main", approved["id"]]
    del old


# -- previews on /ws/display ---------------------------------------------------------------


def test_target_and_profile_previews(client: TestClient) -> None:
    paper = add_virtual(client, "eink-792x272")
    jar = dict(client.cookies)
    client.cookies.clear()  # previews are public and read-only, like /display/matrix
    try:
        with client.websocket_connect(f"/ws/display?target={paper['id']}") as ws:
            hello = ws.receive_json()
            assert (hello["width"], hello["height"]) == (792, 272)
            assert hello["display"]["technology"] == "eink"
            assert hello["display"]["pixel_format"] == "MONO1"
            frame = ws.receive_bytes()
            assert len(frame) == 792 * 272 * 3
            assert set(frame) <= {0, 255}
            ws.send_text("ignored")  # messages from clients are ignored
        with client.websocket_connect("/ws/display?profile=lcd-800x480-portrait&app=counter") as ws:
            hello = ws.receive_json()
            assert (hello["width"], hello["height"], hello["app"]) == (480, 800, "counter")
            assert hello["display"]["render_profile"] == "colour"
            assert len(ws.receive_bytes()) == 480 * 800 * 3
        with client.websocket_connect("/ws/display?profile=tv-1x1") as ws:
            assert ws.receive()["code"] == 1008
        with client.websocket_connect("/ws/display?target=virt_nothere00") as ws:
            assert ws.receive()["code"] == 1008
    finally:
        client.cookies.update(jar)


# -- backup --------------------------------------------------------------------------------


def test_backup_and_restore_targets_without_tokens(client: TestClient) -> None:
    add_virtual(client, "lcd-800x480", "Desk")
    device, device_id = pair(client, "eink-792x272", "Hall")
    client.put("/api/targets/main", json={"name": "Matrix", "group": ""})
    backup = client.get("/api/settings/backup").json()
    text = json.dumps(backup)
    assert device.pairing is not None
    assert device.pairing.token not in text
    assert "token" not in text
    assert "phd1_" not in text
    assert [t["name"] for t in backup["targets"]] == ["Desk", "Hall"]
    assert backup["main_target"]["name"] == "Matrix"

    other = add_virtual(client, "amoled-240x536", "Extra")
    restored = client.post("/api/settings/restore", json=backup)
    assert restored.status_code == 200, restored.text
    targets = client.get("/api/targets").json()
    assert [t["name"] for t in targets] == ["Matrix", "Desk", "Hall"]
    assert other["id"] not in [t["id"] for t in targets]
    hall = next(t for t in targets if t["id"] == device_id)
    assert hall["status"] in ("online", "pending", "sleeping", "offline")  # its token survives


def test_device_offline_event(make_boot: Callable[..., BootConfig]) -> None:
    clock = FakeClock()
    with running(make_boot(), clock=clock, builtins=(*BUILTIN_APPS, CounterApp)) as client:
        device, target_id = pair(client, "eink-792x272", "Hall")
        device.wake()

        def events() -> list[str]:
            return [e["message"] for e in client.get("/api/events").json()]

        client.portal.call(clock.advance, timedelta(hours=2).total_seconds())  # type: ignore[union-attr]
        wait_for(lambda: "Display Hall is offline" in events())
        assert client.get(f"/api/targets/{target_id}").json()["status"] == "offline"
        device.wake()
        wait_for(lambda: "Display Hall is back" in events())
