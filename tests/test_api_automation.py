"""Automation settings, events and the takeover through the HTTP API."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.apps import BUILTIN_APPS
from pixelhub.providers.adsb import AdsbLolTraffic, Traffic
from pixelhub.sdk import AppContext, AppManifest, AppPlugin, Canvas, NoConfig, RenderContext
from tests.apiclient import hub_of, running, wait_for
from tests.fakes import FakeClock
from tests.test_aircraft import jfk

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig

JSON = {"content-type": "application/json"}
ALERTS = {"id": "alerts", "name": "Alerts", "action": {"kind": "alert"}, "cooldown_s": 0}


class RadarApp(AppPlugin[NoConfig]):
    """Raises an event as soon as it starts, like an app that spots an aircraft."""

    manifest = AppManifest(id="radar", name="Radar", version="1.0.0", refresh_interval=3600)

    async def start(self, ctx: AppContext) -> None:
        ctx.emit_event("overhead", "Aircraft overhead", detail="BAW123", priority="high")

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        canvas.fill((0, 0, 255))


@pytest.fixture
def client(make_boot: Callable[..., BootConfig]) -> Iterator[TestClient]:
    with running(make_boot()) as c:
        yield c


def put(client: TestClient, **fields: Any) -> dict[str, Any]:
    settings = client.get("/api/automation").json()["settings"]
    response = client.put("/api/automation", json=settings | fields)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def test_defaults_and_shape(client: TestClient) -> None:
    body = client.get("/api/automation").json()
    assert body["settings"]["playlists"] == [
        {"id": "default", "name": "Default", "default_dwell_s": 30, "items": []}
    ]
    assert body["settings"]["default"] == {"kind": "app", "app": "clock"}
    assert body["sun"] is None  # no location yet
    status = body["status"]
    assert (status["active"], status["mode"], status["reason"]["label"]) == (
        "clock",
        "default",
        "Default",
    )
    assert (status["brightness"], status["night"], status["queued"]) == (100, False, [])
    client.put(
        "/api/settings/general",
        json={"timezone": "Europe/London", "location": {"latitude": 51.5, "longitude": -0.13}},
    )
    body = client.get("/api/automation").json()
    assert body["timezone"] == "Europe/London"
    assert body["sun"]["date"] == "2026-11-28"
    assert body["sun"]["sunrise"].startswith("2026-11-28T07:")
    assert body["sun"]["polar"] is None


@pytest.mark.parametrize(
    ("fields", "loc"),
    [
        (
            {
                "rules": [
                    {
                        "id": "r",
                        "name": "R",
                        "start": "07:00",
                        "end": "08:00",
                        "target": {"kind": "playlist", "playlist": "nope"},
                    }
                ]
            },
            ["body", "rules", 0, "target", "playlist"],
        ),
        (
            {"playlists": [{"id": "a", "name": "A"}, {"id": "a", "name": "B"}]},
            ["body", "playlists", 1, "id"],
        ),
        ({"night": {"enabled": True, "app": "nope"}}, ["body", "night", "app"]),
        (
            {"brightness": {"enabled": True, "points": [{"at": "sunset", "brightness": 5}]}},
            ["body", "brightness", "points", 0, "at"],
        ),
        (
            {
                "rules": [
                    {
                        "id": "r",
                        "name": "R",
                        "start": "7",
                        "end": "08:00",
                        "target": {"kind": "app", "app": "clock"},
                    }
                ]
            },
            ["body", "rules", 0, "start"],
        ),
        (
            {"triggers": [{"id": "t", "name": "T", "hold_s": 60, "max_hold_s": 30}]},
            ["body", "triggers", 0],
        ),
    ],
)
def test_validation_errors_point_at_the_field(
    client: TestClient, fields: dict[str, Any], loc: list[Any]
) -> None:
    settings = client.get("/api/automation").json()["settings"]
    response = client.put("/api/automation", json=settings | fields)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == loc


def test_event_without_trigger_is_only_logged(client: TestClient) -> None:
    body = client.post("/api/events", json={"kind": "ping", "title": "Hello"}).json()
    assert (body["outcome"], body["trigger"]) == ("unmatched", None)
    assert body["status"]["active"] == "clock"
    messages = [e["message"] for e in client.get("/api/events").json()]
    assert "api/ping: Hello (unmatched)" in messages


def test_alert_takeover_and_dismiss(client: TestClient) -> None:
    put(client, triggers=[ALERTS])
    plain = client.get("/api/display/frame.png").content
    body = client.post(
        "/api/events",
        json={"kind": "down", "title": "NAS offline", "detail": "HTTP 503", "priority": "high"},
    ).json()
    assert body["outcome"] == "shown"
    status = body["status"]
    assert (status["active"], status["mode"]) == ("alert", "event")
    assert status["reason"] == {
        "label": "Event: NAS offline",
        "until": "2026-11-28T21:48:08Z",
        "returns_to": "clock",
    }
    assert status["interruption"]["priority_name"] == "high"
    assert client.get("/api/display").json()["active_app"] == "alert"
    takeover = client.get("/api/display/frame.png").content
    assert takeover != plain
    assert hub_of(client).alert_content() is not None
    assert client.delete("/api/events/active", headers=JSON).status_code == 204
    assert client.get("/api/display").json()["active_app"] == "clock"
    assert client.delete("/api/events/active", headers=JSON).status_code == 404


def test_event_validation(client: TestClient) -> None:
    for bad in [
        {"kind": "Has Spaces", "title": "x"},
        {"kind": "ok", "title": ""},
        {"kind": "ok", "title": "x", "priority": "urgent"},
        {"kind": "ok", "title": "x", "priority": 101},
        {"kind": "ok", "title": "x", "hold_s": 0},
        {"kind": "ok", "title": "x", "extra": 1},
    ]:
        assert client.post("/api/events", json=bad).status_code == 422, bad


def test_interruption_ends_and_returns(make_boot: Callable[..., BootConfig]) -> None:
    clock = FakeClock()
    with running(make_boot(), clock=clock) as client:
        put(client, triggers=[ALERTS | {"hold_s": 10}])
        client.post("/api/events", json={"kind": "x", "title": "Brief"})
        assert client.get("/api/display").json()["active_app"] == "alert"
        client.portal.call(clock.advance, 10)  # type: ignore[union-attr]
        assert client.get("/api/display").json()["active_app"] == "clock"


def test_app_events_interrupt_with_the_app(make_boot: Callable[..., BootConfig]) -> None:
    """A trigger's source app runs in the background, so it can notice things."""
    with running(make_boot(), builtins=[*BUILTIN_APPS, RadarApp]) as client:
        trigger = {"id": "radar", "name": "Aircraft", "source": "radar", "min_priority": "high"}
        put(client, triggers=[trigger])
        wait_for(lambda: client.get("/api/display").json()["active_app"] == "radar")
        status = client.get("/api/automation").json()["status"]
        assert status["interruption"]["detail"] == "BAW123"
        assert status["reason"]["label"] == "Event: Aircraft overhead"
        assert hub_of(client).engine.is_running("radar")
        assert client.delete("/api/events/active", headers=JSON).status_code == 204
        put(client, triggers=[])
        assert not hub_of(client).engine.is_running("radar")


def test_night_mode_dims_the_display(client: TestClient) -> None:
    night = {"enabled": True, "start": "21:00", "end": "06:00", "brightness": 12}
    body = put(client, night=night)
    assert (body["status"]["night"], body["status"]["brightness"]) == (True, 12)
    assert client.get("/api/display/settings").json()["brightness"] == 100  # setting kept
    assert hub_of(client).engine.brightness == 12
    with client.websocket_connect("/ws/display") as ws:
        assert ws.receive_json()["brightness"] == 12
    put(client, night=night | {"enabled": False})
    assert hub_of(client).engine.brightness == 100


def test_pin_until_the_next_rule_boundary(client: TestClient) -> None:
    rule = {
        "id": "late",
        "name": "Late",
        "start": "23:00",
        "end": "23:30",
        "target": {"kind": "app", "app": "testpattern"},
    }
    put(client, rules=[rule])
    status = client.post("/api/display/active", json={"app": "weather"}).json()
    assert status["pin"] == {"app": "weather", "until": "2026-11-28T23:00:00Z"}


def test_builtin_aircraft_app_takes_over_and_hands_back(
    make_boot: Callable[..., BootConfig], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the live path (using recorded JFK traffic here) should interrupt the clock."""

    async def recorded(_provider: AdsbLolTraffic, _client: object) -> Traffic:
        return jfk()

    monkeypatch.setattr(AdsbLolTraffic, "fetch", recorded)
    with running(make_boot()) as client:
        client.put("/api/settings/data", json={"simulate": True})
        airport = {"name": "JFK", "latitude": 40.64, "longitude": -73.78}
        client.put(
            "/api/settings/general", json={"timezone": "America/New_York", "location": airport}
        )
        config = {"notify": True, "notify_radius": 50, "radius": 150, "hide_ground": False}
        assert client.put("/api/apps/aircraft/config", json={"config": config}).status_code == 200
        trigger = {
            "id": "planes",
            "name": "Aircraft",
            "source": "aircraft",
            "kind": "aircraft.overhead",
            "cooldown_s": 0,
        }
        put(client, triggers=[trigger])
        wait_for(lambda: client.get("/api/apps/aircraft/state").json()["state"].get("simulated"))
        assert client.get("/api/display").json()["active_app"] == "clock"
        assert client.get("/api/automation").json()["status"]["queued"] == []
        mode = {"simulate": True, "providers": {"adsb-lol": "live"}}
        assert client.put("/api/settings/data", json=mode).is_success
        wait_for(lambda: client.get("/api/display").json()["active_app"] == "aircraft", 15)
        status = client.get("/api/automation").json()["status"]
        assert status["interruption"]["kind"] == "aircraft.overhead"
        assert status["interruption"]["title"].endswith("OVERHEAD")
        assert status["reason"]["returns_to"] == "clock"
        # Several aircraft are in range: each waits its turn, then the clock comes back.
        put(client, triggers=[])  # no new interruptions from here on
        for _ in range(20):
            if client.delete("/api/events/active", headers=JSON).status_code == 404:
                break
        assert client.get("/api/automation").json()["status"]["queued"] == []
        assert client.get("/api/display").json()["active_app"] == "clock"


def test_preview_draft_priority_night_and_fallback(client: TestClient) -> None:
    assert client.put("/api/settings/general", json={"timezone": "Asia/Tokyo"}).is_success
    clock = {"kind": "app", "app": "clock"}
    empty = {"kind": "playlist", "playlist": "default"}
    first = {
        "id": "one",
        "name": "One",
        "start": "00:00",
        "end": "08:00",
        "days": ["sun"],
        "target": clock,
    }
    settings = client.get("/api/automation").json()["settings"]
    draft = settings | {
        "default": empty,
        "rules": [
            first | {"id": "empty", "target": empty},
            first,
            first | {"id": "two", "start": "07:00", "end": "09:00"},
        ],
        "night": {"enabled": True, "app": "testpattern", "start": "23:00", "end": "06:00"},
    }
    response = client.post("/api/automation/preview", json={"settings": draft})
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["today"] == "2026-11-29"
    assert plan["unavailable"] == [0]
    sunday = plan["days"][6]
    assert sunday["date"] == plan["today"]
    blocks = sunday["blocks"]
    assert [(b["start"], b["source"], b["rule"]) for b in blocks] == [
        ("00:00", "night", None),
        ("06:00", "rule", 1),
        ("07:00", "rule", 1),
        ("08:00", "rule", 2),
        ("09:00", "idle", None),
        ("23:00", "night", None),
    ]
    assert blocks[2]["overrides"] == [2]
    assert blocks[4]["target"] == clock
    assert client.get("/api/automation").json()["settings"] == settings
    screen = client.post("/api/targets/virtual", json={"profile": "led-128x64"}).json()["id"]
    independent = client.post("/api/automation/preview", json={"settings": draft, "screen": screen})
    assert independent.json()["days"][6]["blocks"][0]["rule"] == 1


def test_saved_presets_are_validated_and_inactive(client: TestClient) -> None:
    preset = {
        "id": "p",
        "name": "P",
        "start": "00:00",
        "end": "00:00",
        "target": {"kind": "app", "app": "testpattern"},
    }
    result = put(client, presets=[preset])
    assert result["status"]["active"] == "clock"
    assert client.get("/api/automation").json()["settings"]["presets"][0]["name"] == "P"
    assert client.put("/api/automation", json={"rules": []}).is_success
    assert client.get("/api/automation").json()["settings"]["presets"][0]["name"] == "P"
    invalid = preset | {"target": {"kind": "playlist", "playlist": "missing"}}
    assert client.put("/api/automation", json={"presets": [invalid]}).status_code == 422


def test_scrub_saved_playback_and_followers(client: TestClient) -> None:
    url = "/api/automation/time-machine"
    assert client.put("/api/settings/general", json={"timezone": "America/New_York"}).is_success
    assert client.get(url + "?day=-27").json()["seconds"] == 25 * 3600
    assert client.get(url + "?day=365").status_code == 422
    playlist = {
        "id": "round",
        "name": "Round",
        "default_dwell_s": 17,
        "items": [{"app": "clock", "duration_s": 12}, {"app": "testpattern"}, {"app": "weather"}],
    }
    cycle = {"kind": "playlist", "playlist": "round"}
    rules = [
        {
            "id": "one",
            "name": "Weekend",
            "days": ["sun"],
            "start": "10:00",
            "end": "11:00",
            "target": cycle,
        }
    ]
    put(client, playlists=[playlist], rules=rules)
    assert client.put("/api/apps/weather/enabled", json={"enabled": False}).is_success

    def screen(name: str) -> str:
        return str(
            client.post(
                "/api/targets/virtual", json={"profile": "led-128x64", "name": name}
            ).json()["id"]
        )

    follower, own, fixed = screen("Desk"), screen("Wall"), screen("Kitchen")
    assignment = {"kind": "weekly", "default": cycle, "rules": rules}
    assert client.put(f"/api/targets/{own}", json={"assignment": assignment}).is_success
    assert client.put(
        f"/api/targets/{fixed}", json={"assignment": {"kind": "app", "app": "weather"}}
    ).is_success
    before = client.get("/api/automation").json()
    result = client.get(url)
    assert result.is_success, result.text
    plan = result.json()
    assert plan["date"] == "2026-11-29"
    assert plan["followers"] == {follower: "Desk"}
    main, wall, kitchen = plan["tracks"]
    assert main["slots"][1] == {
        "reason": "Weekend",
        "start_s": 36000,
        "anchor_s": 36000,
        "target": cycle,
    }
    assert main["playlists"]["round"] == [
        {"app": "clock", "seconds": 12},
        {"app": "testpattern", "seconds": 17},
    ]
    assert [slot["anchor_s"] for slot in wall["slots"]] == [0, 0, 0]
    assert kitchen["slots"][0]["reason"] == "Fallback"
    assert kitchen["slots"][0]["target"]["app"] == "clock"
    assert client.get("/api/automation").json() == before


def test_time_machine_browser_rotation(client: TestClient) -> None:
    pages = [{"id": "p1", "name": "Morning"}, {"id": "p2", "name": "Evening", "dwell_s": 45}]
    board = client.post(
        "/api/dashboards",
        json={
            "dashboard": {
                "name": "Wall",
                "pages": pages,
                "display": {"rotate": True, "dwell_s": 30},
            }
        },
    )
    assert board.status_code == 201, board.text
    screen = client.post(
        "/api/dashboards/screens",
        json={"name": "Lounge", "dashboard_id": board.json()["dashboard"]["id"], "page_id": "p2"},
    )
    assert screen.status_code == 201, screen.text
    plan = client.get("/api/automation/time-machine").json()
    assert plan["dashboards"][0]["pages"] == [
        {"app": "Evening", "seconds": 45},
        {"app": "Morning", "seconds": 30},
    ]
