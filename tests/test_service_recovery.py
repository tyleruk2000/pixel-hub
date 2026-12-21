"""Recover in place without restarting the hub or removing the display."""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx
import pytest

from pixelhub.apps import BUILTIN_APPS
from pixelhub.apps.uk_rail import SECRET
from pixelhub.core.hub import open_hub
from pixelhub.devices.encode import KEYFRAME, unpack_header
from pixelhub.devices.virtual import PushSession, VirtualDevice
from pixelhub.providers.raildata import RailDataBoard, SimulatedBoard
from tests.apiclient import hub_of, running, wait_for
from tests.devicekit import Transport, caps, connect, device_http, pair
from tests.fakes import FakeClock, RecordingSink, settle

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pixelhub.config import BootConfig
    from pixelhub.providers.raildata import StationBoard


async def test_rotate_rail_credential_on_active_displays(
    make_boot: Callable[..., BootConfig], monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = FakeClock()
    calls = []
    connected = True

    async def fetch(board: RailDataBoard, _client: httpx.AsyncClient) -> StationBoard:
        calls.append(board._api_key)
        if not connected:
            raise httpx.ConnectError("offline")
        if board._api_key == "expired":
            response = httpx.Response(
                401, request=httpx.Request("GET", "https://rail.example.test")
            )
            response.raise_for_status()
        return SimulatedBoard(board.crs, board.kind).sample(clock.now())

    monkeypatch.setattr(RailDataBoard, "fetch", fetch)
    hub = open_hub(make_boot(), builtins=BUILTIN_APPS, clock=clock)
    await hub.start()
    try:
        app = await hub.set_app_config("uk_rail", {"stations": ["WNT"]})
        displays = [hub.engine.attach("uk_rail", w, w // 2, RecordingSink()) for w in (64, 128)]
        await settle(60)
        assert app.plugin.state()["problem"] == "NO KEY"
        await hub.set_secret(SECRET, "expired")
        await clock.advance(2)
        assert calls == ["expired"]
        assert app.plugin.state()["problem"] is None
        assert hub.providers.statuses()[0].state == "error"
        await hub.set_secret(SECRET, "replacement")
        await clock.advance(2)
        assert calls == ["expired", "replacement"]
        assert app.plugin.state()["stations"][0]["crs"] == "WNT"
        assert "replacement" not in str(hub.providers.statuses())
        connected = False
        await clock.advance(600)
        assert hub.providers.statuses()[0].state == "error"
        assert hub.providers.statuses()[0].stale
        connected = True
        await clock.advance(60)
        assert hub.providers.statuses()[0].state == "ok"
        await hub.delete_secret(SECRET)
        assert app.plugin.state()["problem"] == "NO KEY"
        assert not hub.providers.statuses()
        for screen in displays:
            await hub.engine.detach(screen)
    finally:
        await hub.stop()


def test_unacknowledged_frame_disconnect_and_hub_restart(
    make_boot: Callable[..., BootConfig], tmp_path: Path
) -> None:
    """A fresh stream starts with a keyframe even if the previous one lost its ACK."""
    boot = make_boot()
    state = tmp_path / "virtual" / "display.json"
    with running(boot) as client:
        device, key = pair(client, "led-128x64", state_file=state)
        url = f"/api/targets/{key}"
        assignment = {"kind": "app", "app": "living_city"}
        assert client.put(url, json={"assignment": assignment}).is_success
        wait_for(lambda: hub_of(client).devices.runtime(key).app == "living_city")
        for _ in range(2):
            with connect(client, device) as ws:
                stream = PushSession(device, Transport(ws))
                stream.hello()
                assert stream.next_frame().result == "shown"
                assert unpack_header(stream.messages[0]).type == KEYFRAME
    with running(boot) as client, device_http(client) as http:
        assert client.get(url).json()["assignment"] == assignment
        restored = VirtualDevice(http, caps("led-128x64"), state_file=state)
        with connect(client, restored) as ws:
            stream = PushSession(restored, Transport(ws))
            stream.hello()
            frame = stream.next_frame()
            assert frame.result == "shown"
            assert unpack_header(stream.messages[0]).type == KEYFRAME
            stream.ack(frame)


def test_missing_main_name_is_a_validation_error(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        result = client.put("/api/targets/main", json={})
        assert result.status_code == 422
