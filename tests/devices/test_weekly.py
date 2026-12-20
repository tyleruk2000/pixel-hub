"""Independent schedules use the shared timetable, with a rotation per screen."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from pixelhub.core.errors import ConfigInvalidError
from pixelhub.devices.targets import ShowPlaylist
from pixelhub.devices.virtual import VirtualDevice
from tests.apiclient import hub_of, running, wait_for
from tests.devicekit import caps, device_http, pair
from tests.fakes import FakeClock

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig


def app(name: str) -> dict[str, str]:
    return {"kind": "app", "app": name}


def window(
    name: str, target: dict[str, str], start: str, end: str, day: str = "fri"
) -> dict[str, Any]:
    return {
        "id": name,
        "name": name,
        "enabled": True,
        "start": start,
        "end": end,
        "days": [day],
        "target": target,
        "sun": None,
        "start_date": None,
        "end_date": None,
    }


def weekly(*rules: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "weekly", "default": app("clock"), "rules": list(rules)}


def screen(client: TestClient, name: str) -> str:
    res = client.post("/api/targets/virtual", json={"name": name, "profile": "led-128x64"})
    assert res.is_success, res.text
    return str(res.json()["id"])


def assign(client: TestClient, target: str, assignment: dict[str, Any]) -> None:
    res = client.put(f"/api/targets/{target}", json={"name": target, "assignment": assignment})
    assert res.is_success, res.text
    assert res.json()["assignment"] == assignment


def test_weekly_independent_overnight_priority_and_zone_change(
    make_boot: Callable[..., BootConfig],
) -> None:
    clock = FakeClock(datetime(2026, 12, 18, 23, 59, 50, tzinfo=UTC))
    with running(make_boot(), clock=clock) as client:
        assert client.portal is not None
        assert client.put("/api/settings/general", json={"timezone": "UTC"}).is_success
        hub = hub_of(client)
        main = hub.automation
        a, b = screen(client, "Office"), screen(client, "Hall")
        first, second = hub.devices.runtime(a), hub.devices.runtime(b)
        assert client.put(
            f"/api/targets/{a}/apps/timers/config", json={"config": {"label": "OVEN"}}
        ).is_success
        assign(
            client,
            a,
            weekly(
                window("overnight", app("timers"), "23:00", "00:01"),
                window("weekend", app("testpattern"), "00:00", "01:00", "sat"),
            ),
        )
        assign(client, b, weekly(window("morning", app("testpattern"), "00:00", "00:30", "sat")))
        wait_for(lambda: first.app == "timers" and second.next_switch is not None)
        assert first.attachment
        assert first.attachment.key.instance is first.instances["timers"]
        assert second.app == "clock"
        assert second.next_switch == clock.now() + timedelta(seconds=10)
        assert second.next_app == "testpattern"
        client.portal.call(clock.advance, 10)
        wait_for(
            lambda: (
                second.app == "testpattern"
                and first.next_switch == clock.now() + timedelta(minutes=1)
            )
        )
        assert first.app == "timers"
        assert first.schedule_rule == "overnight"
        assert client.put("/api/apps/timers/enabled", json={"enabled": False}).is_success
        wait_for(lambda: first.schedule_rule == "weekend" and first.app == "testpattern")
        assert client.put("/api/settings/general", json={"timezone": "Asia/Tokyo"}).is_success
        wait_for(lambda: first.app == second.app == "clock")
        assert hub.automation == main
        assert hub.display.value.app == "clock"
        assign(client, b, {"kind": "main"})
        assert client.post("/api/display/active", json={"app": "testpattern"}).is_success
        wait_for(lambda: second.app == "testpattern")
        assert first.app == "clock"


def test_weekly_playlist_input_is_local_and_boundary_beats_rotation(
    make_boot: Callable[..., BootConfig],
) -> None:
    clock = FakeClock(datetime(2026, 12, 18, 9, 59, 50, tzinfo=UTC))
    with running(make_boot(), clock=clock) as client:
        assert client.portal is not None
        assert client.put("/api/settings/general", json={"timezone": "UTC"}).is_success
        settings = client.get("/api/automation").json()["settings"]
        settings["playlists"] = [
            {
                "id": "mix",
                "name": "Mix",
                "default_dwell_s": 30,
                "items": [{"app": "timers"}, {"app": "testpattern"}],
            }
        ]
        assert client.put("/api/automation", json=settings).is_success
        a, b = screen(client, "Office"), screen(client, "Hall")
        first, second = (hub_of(client).devices.runtime(i) for i in (a, b))
        for target in (a, b):
            assign(
                client,
                target,
                weekly(window("mix", {"kind": "playlist", "playlist": "mix"}, "09:00", "10:00")),
            )
        wait_for(lambda: first.app == second.app == "timers")
        assert first.next_switch == clock.now() + timedelta(seconds=10)
        assert first.next_app == "clock"
        result = client.post(
            f"/api/targets/{a}/input", json={"events": [{"kind": "action", "name": "next"}]}
        )
        assert result.json()["results"] == ["playlist next"]
        wait_for(lambda: first.app == "testpattern")
        assert second.app == "timers"
        client.portal.call(clock.advance, 10)
        wait_for(lambda: first.app == second.app == "clock")
        assert first.rotation.playlist is None


def test_weekly_validation_and_conflicting_save(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        target = screen(client, "Desk")
        url = f"/api/targets/{target}"
        bad = weekly(window("bad", {"kind": "playlist", "playlist": "missing"}, "09:00", "10:00"))
        bad["default"] = app("missing")
        result = client.put(url, json={"name": "Desk", "assignment": bad})
        assert result.status_code == 422
        assert [e["loc"] for e in result.json()["detail"]] == [
            ["body", "assignment", "default", "app"],
            ["body", "assignment", "rules", 0, "target", "playlist"],
        ]
        same = window("duplicate", app("clock"), "09:00", "10:00")
        assert (
            client.put(url, json={"name": "Desk", "assignment": weekly(same, same)}).status_code
            == 422
        )
        assign(client, target, weekly())
        stale = client.put(
            url,
            json={
                "name": "Desk",
                "assignment": app("timers"),
                "expected_assignment": {"kind": "main"},
            },
        )
        assert stale.status_code == 409
        assert client.get(url).json()["assignment"] == weekly()


def test_weekly_restore_restart_and_device_replacement(
    make_boot: Callable[..., BootConfig],
) -> None:
    boot = make_boot()
    plan = weekly(window("weekend", app("timers"), "00:00", "00:00", "sat"))
    with running(boot) as client:
        _, target = pair(client, "eink-792x272", "Hall")
        assign(client, target, plan)
        backup = client.get("/api/settings/backup").json()
        assign(client, target, {"kind": "main"})
        assert client.post("/api/settings/restore", json=backup).is_success
        assert client.get(f"/api/targets/{target}").json()["assignment"] == plan
        replacement = VirtualDevice(device_http(client), caps("eink-792x272"))
        registration = replacement.register()
        approved = client.post(
            "/api/devices/approve",
            json={"code": registration["code"], "name": "Hall", "replace": target},
        ).json()
        assert approved["assignment"] == plan
        url = f"/api/targets/{approved['id']}"
    with running(boot, logged_in=False) as client:
        assert client.post("/api/session", json={}).is_success
        assert client.get(url).json()["assignment"] == plan
        backup = client.get("/api/settings/backup").json()
        backup["targets"][0]["assignment"]["rules"].append(
            window("missing", app("unknown"), "09:00", "10:00")
        )
        backup["targets"][0]["assignment"]["default"] = {"kind": "playlist", "playlist": "deleted"}
        assert client.post("/api/settings/restore", json=backup).is_success
        assert client.get(url).json()["assignment"] == plan


def test_shared_playlist_is_protected_until_last_screen_releases_it(
    make_boot: Callable[..., BootConfig],
) -> None:
    with running(make_boot()) as client:
        settings = client.get("/api/automation").json()["settings"]
        playlist = {"kind": "playlist", "playlist": settings["playlists"][0]["id"]}
        a, b = screen(client, "Office"), screen(client, "Hall")
        assign(client, a, playlist)
        assign(client, b, weekly(window("commute", playlist, "09:00", "10:00")))
        without = {**settings, "playlists": []}
        blocked = client.put("/api/automation", json=without)
        assert blocked.status_code == 422
        assert a in blocked.text
        assert b in blocked.text
        assert client.get("/api/automation").json()["settings"] == settings
        assert client.put(f"/api/targets/{a}", json={"assignment": {"kind": "main"}}).is_success
        assert client.put("/api/automation", json=without).status_code == 422
        assign(client, b, {**weekly(), "default": playlist})
        assert client.put("/api/automation", json=without).status_code == 422
        assign(client, b, app("clock"))
        assert client.put("/api/automation", json=without).is_success


def test_concurrent_playlist_delete_and_assignment_cannot_leave_a_dangling_reference(
    make_boot: Callable[..., BootConfig],
) -> None:
    with running(make_boot()) as client:
        hub = hub_of(client)
        target = screen(client, "Hall")
        playlist_id = hub.automation.playlists[0].id
        without = hub.automation.model_copy(update={"playlists": ()})

        async def race() -> None:
            # Start both changes in one event-loop turn. Either write may win.
            results = await asyncio.gather(
                hub.set_automation(without),
                hub.devices.update(
                    target,
                    name=None,
                    group=None,
                    settings=None,
                    assignment=ShowPlaylist(playlist=playlist_id),
                ),
                return_exceptions=True,
            )
            assert sum(isinstance(result, ConfigInvalidError) for result in results) == 1
            assert not any(
                isinstance(result, BaseException) and not isinstance(result, ConfigInvalidError)
                for result in results
            )

        assert client.portal is not None
        client.portal.call(race)
        assignment = hub.devices.runtime(target).target.assignment
        assert isinstance(assignment, ShowPlaylist) == (
            hub.automation.playlist(playlist_id) is not None
        )


def test_weekly_solar_rule_on_an_independent_screen(make_boot: Callable[..., BootConfig]) -> None:
    now = datetime(2026, 12, 18, 12, tzinfo=UTC)
    clock = FakeClock(now)
    with running(make_boot(), clock=clock) as client:
        assert client.portal is not None
        location = {"latitude": 51.5, "longitude": -0.13}
        assert client.put(
            "/api/settings/general", json={"timezone": "UTC", "location": location}
        ).is_success
        target = screen(client, "Hall")
        runtime = hub_of(client).devices.runtime(target)
        rule = window("day", app("testpattern"), "00:00", "00:00")
        assign(client, target, weekly(rule | {"sun": "day"}))
        wait_for(lambda: runtime.app == "testpattern" and runtime.next_switch is not None)
        assert runtime.next_app == "clock"
        assert runtime.next_switch
        assert runtime.next_switch.date() == now.date()
        client.portal.call(clock.advance, (runtime.next_switch - now).total_seconds())
        wait_for(lambda: runtime.app == "clock")
