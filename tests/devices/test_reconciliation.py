"""Protocol points settled with the firmware (firmware/PROTOCOL-NOTES.md N1-N13)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from pixelhub.apps import BUILTIN_APPS
from pixelhub.devices.capabilities import parse_capabilities
from pixelhub.devices.profiles import parse_profile
from pixelhub.devices.virtual import ServerChangedError, VirtualDevice
from tests.apiclient import hub_of, running, wait_for
from tests.devicekit import CounterApp, caps, device_http, pair, ws_headers
from tests.protocol.test_vectors import SCHEMAS, validate

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig

BASE = "/api/device/v1"


@pytest.fixture
def client(make_boot: Callable[..., BootConfig]) -> Iterator[TestClient]:
    CounterApp.count = 0
    CounterApp.inputs = []
    with running(make_boot(), builtins=(*BUILTIN_APPS, CounterApp)) as test_client:
        yield test_client


def counter_paper(client: TestClient) -> tuple[VirtualDevice, str]:
    device, target_id = pair(client, "eink-792x272")
    client.put(
        f"/api/targets/{target_id}",
        json={"name": "P", "assignment": {"kind": "app", "app": "counter"}},
    )
    runtime = hub_of(client).targets.get(target_id)
    assert runtime is not None
    wait_for(lambda: runtime.app == "counter" and runtime.latest is not None)
    return device, target_id


def test_n1_e_paper_profile_reports_no_battery() -> None:
    assert parse_profile("eink-792x272").capabilities.battery is False


def test_n6_full_semver() -> None:
    document = caps("lcd-800x480").model_dump(mode="json")
    for version in ("1.2.3-rc.1+abc", "1.2.3+build.5", "0.1.0"):
        document["firmware_version"] = version
        assert parse_capabilities(document).firmware_version == version
        validate(document, json.loads((SCHEMAS / "capabilities.json").read_text()))
    document["firmware_version"] = "1.2.3+a-b+c"
    with pytest.raises(ValueError, match="firmware_version"):
        parse_capabilities(document)


def test_n2_input_before_frame_shows_in_the_same_wake(client: TestClient) -> None:
    device, _ = counter_paper(client)
    first = device.wake()
    before = device.framebuffer.copy() if device.framebuffer else None
    device.pending_input.append({"kind": "button", "button": "down", "action": "press", "t_ms": 5})
    second = device.wake()
    assert second.status == 200
    assert second.frame_id == (first.frame_id or 0) + 1
    assert device.framebuffer is not None
    assert before is not None
    assert device.framebuffer.tobytes() != before.tobytes()


def test_n2_input_reply_asks_for_a_quick_poll(client: TestClient) -> None:
    device, _ = counter_paper(client)
    device.wake()
    response = device.http.post(
        f"{BASE}/input",
        json={"events": [{"kind": "action", "name": "home", "t_ms": 1}]},
        headers=ws_headers(device),
    )
    assert response.headers["X-PixelHub-Next-Poll"] == "5"  # min_refresh_interval_s
    unchanged = device.wake()  # handled, but the frame did not change: look again soon
    assert (unchanged.status, unchanged.next_poll) == (304, 5)
    ignored = device.http.post(
        f"{BASE}/input",
        json={"events": [{"kind": "action", "name": "back", "t_ms": 2}]},
        headers=ws_headers(device),
    )
    assert "X-PixelHub-Next-Poll" not in ignored.headers


def test_refresh_action_resends_with_a_full_refresh(client: TestClient) -> None:
    device, _ = counter_paper(client)
    device.wake()
    assert device.wake().status == 304
    device.pending_input.append({"kind": "action", "name": "refresh", "t_ms": 3})
    again = device.wake()
    assert (again.status, again.refresh) == (200, "full")


def test_n11_done_commands_leave_the_config(client: TestClient) -> None:
    device, target_id = pair(client, "eink-792x272")
    device.wake()
    version = device.config["config_version"] if device.config else 0
    client.post(f"/api/targets/{target_id}/commands", json={"command": "restart"})
    device.wake()  # sees the new config version, runs the command, reports it
    assert device.executed
    device.wake()  # the config changed again: the command is gone
    assert device.config is not None
    assert device.config["commands"] == []
    assert device.config["config_version"] == version + 2
    assert len(device.executed) == 1


def test_n12_rate_limited_frame_is_not_a_failure(client: TestClient) -> None:
    device, target_id = pair(client, "eink-792x272")
    runtime = hub_of(client).targets.get(target_id)
    assert runtime is not None
    assert runtime.link is not None
    for _ in range(60):
        runtime.link.limited("frame")
    result = device.pull()
    assert result.status == 429
    assert result.next_poll >= 5


def test_n9_server_change_stops_before_the_token_is_sent(client: TestClient) -> None:
    device, _ = pair(client, "eink-792x272")
    assert device.pairing is not None
    device.pairing.server_id = "srv_ffffffffffffffff"
    with pytest.raises(ServerChangedError):
        device.wake()
    assert device.frame_id is None


def test_n5_pending_expiry_never_grows(client: TestClient) -> None:
    device = VirtualDevice(device_http(client), caps("eink-792x272"))
    registration = device.register()
    entry = hub_of(client).devices.pairing.entry(registration["pairing_id"])
    assert entry is not None
    assert not device.poll_pairing(registration)
    assert registration["_expires_in_s"] <= registration["expires_in_s"]
