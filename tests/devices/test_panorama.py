"""A panorama is one atomic change across matched independent displays."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from pixelhub.store import TargetRecord
from pixelhub.store.database import StoreError
from tests.apiclient import hub_of, running
from tests.devices.test_targets import add_virtual

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.config import BootConfig


def test_panorama(make_boot: Callable[..., BootConfig]) -> None:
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
        result = client.post(url, json={"panels": [b, a], "scene": "harbour", "weather": False})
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
                "panel": i,
                "panels": 2,
                "scene": "harbour",
                "clock": True,
                "weather": False,
                "aircraft": False,
            }
