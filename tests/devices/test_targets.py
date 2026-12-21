"""Display targets: migration, management API, assignments, previews, backup, events."""

from __future__ import annotations

import asyncio
import io
import json
import sqlite3
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest
from PIL import Image

from pixelhub.apps import BUILTIN_APPS
from pixelhub.core.devices import DeviceNotFoundError
from pixelhub.devices.virtual import VirtualDevice
from pixelhub.store import MIGRATIONS, Store
from pixelhub.store.database import connect, prepare_data_dir, schema_version
from tests.apiclient import hub_of, running, wait_for
from tests.devicekit import CounterApp, caps, device_http, pair, ws_headers
from tests.fakes import FakeClock, StaticApp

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
    config_url = "/api/device/v1/config"
    first_config = old.http.get(config_url, headers=ws_headers(old)).json()
    override = client.put(
        f"/api/targets/{old_id}/apps/uk_rail/config", json={"config": {"stations": ["WNT"]}}
    )
    assert override.is_success
    device_config = old.http.get(config_url, headers=ws_headers(old)).json()
    assert device_config["config_version"] == first_config["config_version"]
    assert "WNT" not in json.dumps(device_config)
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
    moved = client.get(f"/api/targets/{approved['id']}/apps/uk_rail/config").json()
    assert moved["inherited"] is False
    assert moved["config"]["stations"] == ["WNT"]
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


def test_independent_clock_frames_inheritance_reset_and_restart(
    make_boot: Callable[..., BootConfig],
) -> None:
    boot = make_boot()
    with running(boot) as client:
        first = add_virtual(client, "led-128x64")["id"]
        second = add_virtual(client, "led-128x64")["id"]
        url = f"/api/targets/{first}/apps/clock/config"
        second_url = f"/api/targets/{second}/apps/clock/config"
        global_config = client.get("/api/apps/clock").json()["config"]
        assert client.get(url).json() == {"config": global_config, "inherited": True}
        for path, colour in [(url, "#ff0000"), (second_url, "#00ff00")]:
            response = client.put(path, json={"config": {"color": colour}})
            assert response.status_code == 200, response.text
            assert response.json()["inherited"] is False
        assert client.get(f"/api/targets/{first}").json()["configured_apps"] == ["clock"]
        assert client.get("/api/targets/main").json()["configured_apps"] == []
        assert client.get("/api/apps/clock").json()["config"] == global_config

        def colours(target_id: str) -> set[tuple[int, ...] | float]:
            runtime = hub_of(client).devices.runtime(target_id)
            assert runtime.app in ("clock", None)
            if runtime.latest is None:
                return set()
            assert runtime.latest.app_id == "clock"
            return {colour for _, colour in runtime.latest.to_image().getcolors() or []}

        wait_for(lambda: (255, 0, 0) in colours(first) and (0, 255, 0) in colours(second))
        bad = client.put(url, json={"config": {"timezone": "no-such-zone"}})
        assert bad.status_code == 422
        assert bad.json()["detail"][0]["loc"] == ["body", "config", "timezone"]
        assert client.get(url).json()["inherited"] is False

    with running(boot, logged_in=False) as client:
        assert client.post("/api/session", json={}).is_success
        wait_for(lambda: (255, 0, 0) in colours(first) and (0, 255, 0) in colours(second))
        blue = {"color": "#0000ff"}
        shared = client.put("/api/apps/clock/config", json={"config": blue}).json()["config"]
        assert client.delete(url, headers=JSON).json() == {"config": shared, "inherited": True}
        wait_for(lambda: (0, 0, 255) in colours(first) and (0, 255, 0) in colours(second))
        assert client.get(f"/api/targets/{first}").json()["configured_apps"] == []


def test_rail_boards_share_matching_fetches_and_release_on_removal(client: TestClient) -> None:
    client.put("/api/settings/data", json={"simulate": True})
    client.put("/api/settings/secrets/rdm_ldb_api_key", json={"value": "simulated"})
    first = add_virtual(client, "led-128x64")["id"]
    second = add_virtual(client, "led-128x64")["id"]
    for target_id, stations in [(first, ["wnt"]), (second, ["WNT", "KGX"])]:
        base = f"/api/targets/{target_id}"
        response = client.put(
            base + "/apps/uk_rail/config", json={"config": {"stations": stations}}
        )
        assert response.status_code == 200, response.text
        client.put(base, json={"name": "Board", "assignment": {"kind": "app", "app": "uk_rail"}})

    def subscribers() -> list[int]:
        return sorted(
            s.subscribers
            for s in hub_of(client).providers.statuses()
            if s.provider_id == "raildata-ldb"
        )

    wait_for(lambda: subscribers() == [1, 2])
    assert client.get("/api/apps/uk_rail").json()["config"]["stations"] == []
    assert client.delete(f"/api/targets/{second}", headers=JSON).status_code == 204
    wait_for(lambda: subscribers() == [0, 1])
    assert client.delete(f"/api/targets/{first}/apps/uk_rail/config", headers=JSON).is_success
    wait_for(lambda: subscribers() == [0, 0])


def test_private_timer_display_input_and_storage_are_isolated(client: TestClient) -> None:
    target_id = add_virtual(client, "led-128x64")["id"]
    base = f"/api/targets/{target_id}"
    assert client.put(
        base + "/apps/timers/config", json={"config": {"timer_minutes": 2}}
    ).is_success
    client.put(base, json={"name": "Oven", "assignment": {"kind": "app", "app": "timers"}})
    runtime = hub_of(client).devices.runtime(target_id)
    wait_for(lambda: runtime.latest is not None and runtime.latest.app_id == "timers")
    reply = client.post(base + "/input", json={"events": [{"kind": "action", "name": "select"}]})
    assert reply.is_success
    assert client.get("/api/apps/timers/state").json()["state"]["status"] == "stopped"
    assert hub_of(client).engine.storage("timers").get("timer") is None
    client.put(base, json={"name": "Oven", "assignment": {"kind": "app", "app": "clock"}})
    wait_for(lambda: runtime.latest is not None and runtime.latest.app_id == "clock")
    wait_for(lambda: bool(hub_of(client).store.app_data(f"{target_id}.timers")))
    assert client.delete(base, headers=JSON).status_code == 204
    assert hub_of(client).store.app_data(f"{target_id}.timers") == {}


def test_private_timer_event_does_not_interrupt_the_main_display(
    make_boot: Callable[..., BootConfig],
) -> None:
    clock = FakeClock()
    with running(make_boot(), clock=clock) as client:
        settings = client.get("/api/automation").json()["settings"]
        settings["triggers"] = [
            {
                "id": "timer-alert",
                "name": "Timer alert",
                "source": "timers",
                "kind": "timer.finished",
                "action": {"kind": "alert"},
            }
        ]
        assert client.put("/api/automation", json=settings).is_success
        target_id = add_virtual(client, "led-128x64")["id"]
        base = f"/api/targets/{target_id}"
        assert client.put(
            base + "/apps/timers/config", json={"config": {"timer_minutes": 0.25, "label": "OVEN"}}
        ).is_success
        assert client.put(
            base, json={"name": "Oven", "assignment": {"kind": "app", "app": "timers"}}
        ).is_success
        runtime = hub_of(client).devices.runtime(target_id)
        wait_for(lambda: runtime.latest is not None and runtime.latest.app_id == "timers")
        response = client.post(
            base + "/input", json={"events": [{"kind": "action", "name": "select"}]}
        )
        assert response.json()["results"] == ["select → timers"]
        private_timer = runtime.instances["timers"].app.plugin
        wait_for(lambda: private_timer.state()["status"] == "running")

        assert client.portal is not None
        client.portal.call(clock.advance, 16)
        wait_for(lambda: private_timer.state()["status"] == "finished")
        assert client.get("/api/display").json()["active_app"] == "clock"
        assert not any(
            "OVEN DONE" in event["message"] for event in client.get("/api/events").json()
        )


def test_main_announcement_only_overlays_shared_schedule_frames(
    make_boot: Callable[..., BootConfig],
) -> None:
    clock = FakeClock()
    with running(make_boot(), clock=clock, builtins=(*BUILTIN_APPS, StaticApp)) as client:
        settings = client.get("/api/automation").json()["settings"]
        settings.update(
            default={"kind": "app", "app": "static"},
            triggers=[
                {
                    "id": "announcement",
                    "name": "Announcement",
                    "announce_s": 15,
                    "action": {"kind": "alert"},
                }
            ],
        )
        assert client.put("/api/automation", json=settings).is_success
        hub = hub_of(client)
        follower_id = add_virtual(client, "led-128x64")["id"]
        own_id = add_virtual(client, "led-128x64")["id"]
        assert client.put(
            f"/api/targets/{own_id}",
            json={"name": "Own app", "assignment": {"kind": "app", "app": "static"}},
        ).is_success
        custom_id = add_virtual(client, "led-128x64")["id"]
        assert client.put(
            f"/api/targets/{custom_id}/apps/static/config", json={"config": {}}
        ).is_success

        def frame(target_id: str) -> bytes:
            current = hub.devices.runtime(target_id).latest
            return current.data if current is not None and current.app_id == "static" else b""

        wait_for(lambda: all(frame(target_id) for target_id in (follower_id, own_id, custom_id)))
        before = frame(follower_id)
        assert before == frame(own_id) == frame(custom_id)
        event = client.post("/api/events", json={"kind": "notice", "title": "Main announcement"})
        assert event.is_success
        assert event.json()["status"]["pending"] is not None
        assert client.portal is not None
        client.portal.call(clock.advance, 1)
        wait_for(lambda: frame(follower_id) != before)
        assert frame(own_id) == before
        assert frame(custom_id) == before


def test_restore_validates_display_app_settings_before_changing_displays(
    client: TestClient,
) -> None:
    first = add_virtual(client, "led-128x64")["id"]
    url = f"/api/targets/{first}/apps/uk_rail/config"
    assert client.put(url, json={"config": {"stations": ["WNT"]}}).is_success
    backup = client.get("/api/settings/backup").json()
    assert backup["targets"][0]["app_configs"]["uk_rail"]["stations"] == ["WNT"]
    assert client.delete(url, headers=JSON).json()["inherited"]
    assert client.post("/api/settings/restore", json=backup).is_success
    assert client.get(url).json()["config"]["stations"] == ["WNT"]
    backup["targets"][0]["app_configs"]["uk_rail"]["stations"] = ["invalid"]
    restore = client.post("/api/settings/restore", json=backup)
    assert restore.status_code == 422
    assert restore.json()["detail"][0]["loc"] == [
        "body",
        "targets",
        0,
        "app_configs",
        "uk_rail",
        "stations",
    ]
    assert client.get(url).json()["config"]["stations"] == ["WNT"]


@pytest.mark.parametrize("keep_target", [True, False])
def test_restore_serializes_concurrent_display_app_settings(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, *, keep_target: bool
) -> None:
    hub = hub_of(client)
    target_id = add_virtual(client, "led-128x64")["id"]
    url = f"/api/targets/{target_id}/apps/uk_rail/config"
    assert client.put(url, json={"config": {"stations": ["WNT"]}}).is_success
    backup = hub.backup()
    if not keep_target:
        backup = backup.model_copy(update={"targets": []})
    assert client.put(url, json={"config": {"stations": ["KGX"]}}).is_success

    async def concurrent_restore_and_write() -> object:
        store_replaced = asyncio.Event()
        continue_restore = asyncio.Event()
        reconfigure = hub.engine.reconfigure

        async def pause_after_store_replace(app: Any) -> None:
            store_replaced.set()
            await continue_restore.wait()
            await reconfigure(app)

        monkeypatch.setattr(hub.engine, "reconfigure", pause_after_store_replace)
        restore = asyncio.create_task(hub.restore(backup))
        await store_replaced.wait()
        write = asyncio.create_task(
            hub.devices.set_app_config(target_id, "uk_rail", {"stations": ["BKG"]})
        )
        try:
            await asyncio.wait({write}, timeout=0.2)
        finally:
            continue_restore.set()
        await restore
        return (await asyncio.gather(write, return_exceptions=True))[0]

    assert client.portal is not None
    result = client.portal.call(concurrent_restore_and_write)
    if keep_target:
        assert result is None
        assert client.get(url).json()["config"]["stations"] == ["BKG"]
        record = next(record for record in hub.store.targets() if record.id == target_id)
        assert record.document["app_configs"]["uk_rail"]["stations"] == ["BKG"]
    else:
        assert isinstance(result, DeviceNotFoundError)
        assert client.get(url).status_code == 404
        assert target_id not in {record.id for record in hub.store.targets()}


def test_profile_picker_advertises_creatable_virtual_screens(client: TestClient) -> None:
    profiles = client.get("/api/targets/profiles").json()
    by_id = {profile["id"]: profile for profile in profiles}
    assert len(by_id) == len(profiles)
    for key in ("eink-792x272", "lcd-800x480", "lcd-800x480-portrait"):
        profile = by_id[key]
        created = add_virtual(client, key, profile["label"])
        assert created["effective"]["render_profile"] == profile["render_profile"]
        for field in ("native_width", "native_height", "technology"):
            assert created["capabilities"][field] == profile[field]
