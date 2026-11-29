"""Golden end-to-end flows: the virtual device against the real app (ASGI, WebSocket)."""

from __future__ import annotations

import stat
from typing import TYPE_CHECKING

import pytest

from pixelhub.apps import BUILTIN_APPS
from pixelhub.devices.encode import FLAG_FIRST, FLAG_LAST, KEYFRAME, REGION, quantise, unpack_header
from pixelhub.devices.virtual import PushSession, UnpairedError, VirtualDevice
from pixelhub.devices.wsclient import WebSocketClosedError
from tests.apiclient import hub_of, running, wait_for
from tests.devicekit import CounterApp, Transport, bump, caps, connect, device_http, pair

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig


@pytest.fixture
def client(make_boot: Callable[..., BootConfig]) -> Iterator[TestClient]:
    CounterApp.count = 0
    CounterApp.inputs = []
    with running(make_boot(), builtins=(*BUILTIN_APPS, CounterApp)) as test_client:
        yield test_client


def test_pair_approve_pull_304_revoke(client: TestClient, tmp_path: Path) -> None:
    state = tmp_path / "device" / "token.json"
    device = VirtualDevice(device_http(client), caps("eink-792x272"), state_file=state)
    registration = device.register()
    assert registration["code"][3] == "-"

    pending = client.get("/api/devices/pending").json()
    assert [p["model"] for p in pending] == ["virtual-epaper"]
    assert "code" not in pending[0]  # approval needs the code shown on the device
    assert not device.poll_pairing(registration)

    wrong = client.post("/api/devices/approve", json={"code": "AAA-AAA", "name": "Hall"})
    assert wrong.status_code == 422
    target = client.post(
        "/api/devices/approve", json={"code": registration["code"].lower(), "name": "Hall"}
    ).json()
    assert target["status"] == "pending"
    hub_of(client).devices.pairing.entry(registration["pairing_id"]).last_poll = None  # type: ignore[union-attr]
    assert device.poll_pairing(registration)
    assert stat.S_IMODE(state.stat().st_mode) == 0o600
    hub_of(client).devices.pairing.entry(registration["pairing_id"]).last_poll = None  # type: ignore[union-attr]
    again = device.http.get(
        f"/api/device/v1/pairing/{registration['pairing_id']}",
        headers={"Authorization": f"Bearer {registration['poll_secret']}"},
    )
    assert (again.status_code, again.json()["code"]) == (410, "already_collected")

    config = device.fetch_config()
    assert (config["mode"], config["pixel_format"], config["compression"]) == (
        "pull",
        "MONO1",
        "deflate",
    )
    first = device.wake()
    assert (first.status, first.refresh) == (200, "full")
    assert first.next_poll == 23  # the clock's next minute (21:47:38 -> 21:48:00) + 1 s
    assert device.framebuffer is not None and device.framebuffer.size == (792, 272)
    assert device.framebuffer.getcolors() is not None  # black ink on white paper only
    assert {c for _, c in device.framebuffer.getcolors()} == {(0, 0, 0), (255, 255, 255)}
    second = device.wake()
    assert (second.status, second.frame_id) == (304, first.frame_id)

    listed = client.get(f"/api/targets/{target['id']}").json()
    assert listed["status"] == "online"
    assert listed["telemetry"]["rssi_dbm"] == -58
    assert client.get(f"/api/targets/{target['id']}/diagnostics").json()["statuses"]

    assert client.post(f"/api/targets/{target['id']}/revoke", json={}).status_code == 200
    with pytest.raises(UnpairedError, match="token_revoked"):
        device.pull()
    assert device.pairing is None
    assert not state.exists()
    assert client.get(f"/api/targets/{target['id']}").json()["status"] == "revoked"


def test_push_keyframe_region_and_latest_wins(client: TestClient) -> None:
    device, target_id = pair(client, "lcd-800x480")
    put = client.put(
        f"/api/targets/{target_id}",
        json={"name": "Desk", "assignment": {"kind": "app", "app": "counter"}},
    )
    assert put.status_code == 200, put.text
    runtime = hub_of(client).targets.get(target_id)
    assert runtime is not None
    wait_for(lambda: runtime.app == "counter" and runtime.latest is not None)

    with connect(client, device) as ws:
        session = PushSession(device, Transport(ws))
        session.hello(window=1, max_message_bytes=4096)
        keyframe = session.next_frame()
        assert keyframe.result == "shown"
        first = [unpack_header(m) for m in session.messages]
        assert first[0].type == KEYFRAME
        assert all(len(m) <= 4096 for m in session.messages)
        assert first[0].flags & FLAG_FIRST and first[-1].flags & FLAG_LAST

        # No ack yet, so no credit: three renders arrive and only the newest may be sent.
        for _ in range(3):
            seen = runtime.frames.value
            bump(client)
            wait_for(lambda s=seen: runtime.frames.value > s)  # type: ignore[misc]
        session.ack(keyframe)
        update = session.next_frame()
        assert update.result == "shown"
        header = unpack_header(session.messages[0])
        assert header.type == REGION
        assert header.frame_id == keyframe.frame_id + 1  # frames 2 and 3 were never sent
        assert header.w * header.h < 800 * 480 // 2
        newest = runtime.native_image()
        assert newest is not None
        assert device.framebuffer is not None
        assert device.framebuffer.tobytes() == quantise(newest, "RGB565").tobytes()
        session.ack(update)


def test_revoked_push_device_is_closed(client: TestClient) -> None:
    device, target_id = pair(client, "lcd-800x480")
    with connect(client, device) as session:
        transport = Transport(session)
        device.push(transport, frames=1)
        assert client.post(f"/api/targets/{target_id}/revoke", json={}).status_code == 200
        with pytest.raises(WebSocketClosedError) as closed:
            while True:
                transport.receive()
    assert closed.value.code == 4001
