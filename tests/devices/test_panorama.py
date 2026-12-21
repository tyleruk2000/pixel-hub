"""A panorama is one atomic change across matched independent displays."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from pixelhub.devices.virtual import VirtualDevice
from pixelhub.store import TargetRecord
from pixelhub.store.database import StoreError
from tests.apiclient import hub_of, running
from tests.devicekit import caps, device_http
from tests.devices.test_targets import add_virtual

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.config import BootConfig


@pytest.mark.parametrize("scene", ["harbour", "london", "tokyo"])
def test_panorama(make_boot: Callable[..., BootConfig], scene: str) -> None:
    boot = make_boot()
    with running(boot) as client:
        west, east, small, paper = [
            add_virtual(client, profile)
            for profile in ("led-128x64", "led-128x64", "led-64x32", "eink-792x272")
        ]
        a, b, c, d = [
            {"id": t["id"], "expected_assignment": t["assignment"]}
            for t in (west, east, small, paper)
        ]
        url = "/api/targets/panorama"
        store = hub_of(client).store
        before = store.targets()
        for panels in [[a], [a, a], [a, c], [d, b], [a, b, c, d, a]]:
            assert client.post(url, json={"panels": panels}).status_code == 422
        stale = {**b, "expected_assignment": {"kind": "app", "app": "clock"}}
        assert client.post(url, json={"panels": [a, stale]}).status_code == 409
        assert store.targets() == before
        with pytest.raises(StoreError):
            store.update_targets([TargetRecord(a["id"], {}), TargetRecord("missing", {})])
        assert store.targets() == before
        result = client.post(url, json={"panels": [b, a], "scene": scene, "weather": False})
        assert result.status_code == 200, result.text
        assert [item["id"] for item in result.json()] == [east["id"], west["id"]]
        assert [t.id for t in store.targets()] == [t.id for t in before]
        assert store.targets()[2:] == before[2:]
    with running(boot) as client:
        for i, panel in enumerate([b, a], 1):
            path = f"/api/targets/{panel['id']}"
            assert client.get(path).json()["assignment"] == {"kind": "app", "app": "living_city"}
            config = client.get(path + "/apps/living_city/config").json()["config"]
            assert config == {
                "lighting": "local",
                "atmosphere": "automatic",
                "layer": "none",
                "panel": i,
                "panels": 2,
                "scene": scene,
                "clock": True,
                "weather": False,
                "aircraft": False,
            }


def test_panorama_checks_pairing_at_save(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client, device_http(client) as transport:
        first = add_virtual(client, "led-128x64")
        device = VirtualDevice(transport, caps("led-128x64"), sleep=lambda _: None)
        registration = device.register()
        second = client.post(
            "/api/devices/approve", json={"code": registration["code"], "name": "Right"}
        ).json()
        url = "/api/targets/panorama"
        panels = [{"id": p["id"], "expected_assignment": p["assignment"]} for p in (first, second)]
        store = hub_of(client).store
        before = store.targets()
        assert client.post(url, json={"panels": panels}).status_code == 422
        assert store.targets() == before
        assert device.poll_pairing(registration)
        result = client.post(url, json={"panels": panels})
        assert result.status_code == 200, result.text
        for panel in panels:
            panel["expected_assignment"] = {"kind": "app", "app": "living_city"}
        assert client.post(f"/api/targets/{second['id']}/revoke", json={}).status_code == 200
        before = store.targets()
        assert client.post(url, json={"panels": panels, "scene": "summit"}).status_code == 422
        assert store.targets() == before


def test_scene_preview_is_bounded_and_does_not_assign_any_panels(
    make_boot: Callable[..., BootConfig],
) -> None:
    with running(make_boot()) as client:
        store = hub_of(client).store
        before = store.targets()
        url = "/api/targets/panorama/preview/"
        for name in ["alley", "aurora", "dunes", "lighthouse"]:
            result = client.get(url + name + "?panels=3")
            assert result.headers["content-type"] == "image/png"
            assert result.content.startswith(b"\x89PNG")
            assert result.content != client.get(url + name).content
        assert client.get(url + "skyport?panels=5").status_code == 422
        assert client.get(url + "unknown").status_code == 422
        assert store.targets() == before
