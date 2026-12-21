"""Persistence, scope and measurements for the device tools."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import patch

from pixelhub.api.routes.fleet import HISTORY, INTERVAL
from tests.apiclient import hub_of, running
from tests.devicekit import pair
from tests.fakes import FakeClock

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig


def _display(client: TestClient, group: str = "Den", profile: str = "led-64x32") -> str:
    target = client.post("/api/targets/virtual", json={"profile": profile}).json()["id"]
    assert client.put(f"/api/targets/{target}", json={"group": group}).is_success
    return str(target)


def test_layout_and_presets_survive_restart(make_boot: Callable[..., BootConfig]) -> None:
    boot = make_boot()
    url = "/api/fleet/settings"
    with running(boot) as client:
        key = _display(client)
        settings = client.get(url).json()
        settings["plan"]["positions"] = {key: {"x": 22, "y": 91}, "main": {"x": 12, "y": 19}}
        settings["plan"]["rooms"][0] = "Conservatory"
        settings["presets"] = {"Dim lights": {"group": "Den", "assignment": None, "brightness": 32}}
        saved = client.put(url, json=settings)
        assert saved.status_code == 200
        assert client.put(url, json=settings).status_code == 409
        assert (
            client.put(url, json={"plan": {"positions": {"main": {"x": -1, "y": 0}}}}).status_code
            == 422
        )
    with running(boot) as client:
        assert client.get(url).json() == saved.json()
        assert client.request("DELETE", f"/api/targets/{key}", json={}).is_success
        assert key not in client.get(url).json()["plan"]["positions"]
        assert client.put(url, json=saved.json()).status_code == 409
    with running(boot, logged_in=False) as client:
        assert client.get(url).status_code == 401
        assert client.get("/api/fleet/history").status_code == 401


def _review(client: TestClient, *ids: str) -> dict[str, Any]:
    return {
        t["id"]: {"assignment": t["assignment"], "brightness": t["settings"]["brightness"]}
        for t in client.get("/api/targets").json()
        if t["id"] in ids
    }


def test_group_review_stops_partial_or_stale_changes(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        first, second, third = (
            _display(client),
            _display(client),
            _display(client, "Kitchen", "eink-792x272"),
        )
        url = "/api/fleet/apply"
        choice = {"group": "Den", "assignment": {"kind": "app", "app": "clock"}, "brightness": 37}
        review = _review(client, first, second)

        def apply(**updates: Any) -> int:
            return int(client.post(url, json={**choice, "expected": review, **updates}).status_code)

        assert apply(expected=_review(client, first)) == 409
        assert apply(assignment={"kind": "playlist", "playlist": "missing"}) == 422
        assert apply(assignment={"kind": "app", "app": "absent"}) == 422
        assert apply(assignment=None, brightness="keep") == 422
        assert apply(group=None) == 409
        assert _review(client, first, second) == review
        assert client.put(
            f"/api/targets/{second}", json={"assignment": {"kind": "app", "app": "clock"}}
        ).is_success
        assert apply() == 409
        assert _review(client, first)[first] == review[first]
        review = _review(client, first, second)
        assert apply() == 200
        assert all(
            item == {"assignment": choice["assignment"], "brightness": 37}
            for item in _review(client, first, second).values()
        )
        assert _review(client, third)[third]["assignment"] == {"kind": "main"}
        review = _review(client, first, second, third)
        assert apply(group=None) == 200
        assert _review(client, third)[third]["brightness"] is None
        review = _review(client, first, second)
        assert apply(assignment=None, brightness="main") == 200
        assert _review(client, first)[first] == {
            "assignment": choice["assignment"],
            "brightness": None,
        }
        assert client.get("/api/targets/main").json()["assignment"] == {"kind": "schedule"}


def test_history_runs_without_page_and_prunes_removed_displays(
    make_boot: Callable[..., BootConfig],
) -> None:
    boot = make_boot()
    clock = FakeClock()
    with running(boot, clock=clock) as client:
        device, target = pair(client, "led-128x64")
        device.post_status()
        virtual = _display(client)
        url = "/api/fleet/history"
        current = client.get(url).json()
        assert current[target][0]["status"] == "online"
        assert current[virtual][0]["rssi"] is None
        assert client.portal
        for _ in range(HISTORY + 2):
            client.portal.call(clock.advance, INTERVAL)
        samples = client.get(url).json()
        assert len(samples[target]) == HISTORY + 1
        assert set(samples[target][-1]) == {"at", "status", "frames", "rssi"}
        assert samples[target][-1]["status"] == "offline"
        assert samples[virtual][-1]["frames"] > 0
        assert client.request("DELETE", f"/api/targets/{virtual}", json={}).is_success
        client.portal.call(clock.advance, INTERVAL)
        assert hub_of(client).app_data.storage("_fleet").get(virtual) is None
    with running(boot, clock=clock) as client:
        assert len(client.get(url).json()[target]) == HISTORY + 1


def test_doctor_keeps_sampling_when_recap_fails(make_boot: Callable[..., BootConfig]) -> None:

    attempts: list[bool] = []

    def broken_recap(_hub: object) -> None:
        attempts.append(True)
        raise RuntimeError("recap unavailable")

    clock = FakeClock()
    with (
        patch("pixelhub.api.routes.fleet.sample_year", broken_recap),
        running(make_boot(), clock=clock) as client,
    ):
        virtual = _display(client)
        assert client.portal
        for _ in range(3):
            client.portal.call(clock.advance, INTERVAL)
        assert len(attempts) >= 3
        assert len(client.get("/api/fleet/history").json()[virtual]) >= 3
