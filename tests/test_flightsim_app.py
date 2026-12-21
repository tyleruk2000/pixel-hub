"""Run all flight simulator pages and automation from the bundled bridge recording."""

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from pixelhub.apps.flightsim import FlightSimApp
from pixelhub.apps.flightsim.config import FlightSimConfig, Page
from pixelhub.config import BootConfig
from pixelhub.integrations.simbridge.feed import SIM_BRIDGE
from pixelhub.integrations.simbridge.protocol import Event, FlightTelemetry, Status
from pixelhub.integrations.simbridge.state import SimEvent, SimState, Stamped
from pixelhub.providers.simbrief import SimBriefPlan
from pixelhub.providers.vatsim import VATSIM, VatsimFeed
from pixelhub.render import RGB, Align, BitmapFont, Canvas
from pixelhub.sdk import RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester, snapshot
from tests.apiclient import running
from tests.golden import assert_golden
from tests.simreplay import T0, SimReplay

SIZES = (
    (128, 64, RenderProfile.MATRIX),
    (64, 32, RenderProfile.MATRIX),
    (800, 480, RenderProfile.COLOUR),
)


@pytest.mark.parametrize("page", ["pfd", "progress", "map", "systems", "radios"])
async def test_recording_pages(page: Page, tmp_path: Path) -> None:
    replay = SimReplay(FlightSimApp(FlightSimConfig(default_page=page)), "msfs")
    await replay.start()
    await replay.run_to(350.0)
    state = replay.tester.app.state()
    assert state["simulated"] is True
    assert state["progress"]["origin"] == "EGJJ"
    assert state["progress"]["destination"] == "EGJB"
    assert state["progress"]["next_waypoint"] == "HUBSY"
    assert state["progress"]["ete_source"] == "gps"
    # The synthetic flight has a position jump just after takeoff.
    assert state["progress"]["flown_nm"] is None
    for w, h, profile in SIZES:
        canvas = replay.tester.render(w, h, profile=profile)
        assert_golden(canvas.image, f"flightsim_{page}_{w}x{h}_{profile.value}", tmp_path)


async def test_landing_card_and_events(tmp_path: Path) -> None:
    replay = SimReplay(FlightSimApp(FlightSimConfig()), "msfs")
    await replay.start()
    await replay.run_to(669)
    assert [event.kind for event in replay.events] == [
        "flightsim.flight_started",
        "flightsim.takeoff",
        "flightsim.landed",
    ]
    assert replay.events[-1].detail == "-142 FPM"
    assert replay.tester.app.state()["landing"]["fpm"] == -142
    for w, h, profile in (*SIZES, (240, 536, RenderProfile.COLOUR)):
        canvas = replay.tester.render(w, h, profile=profile)
        assert_golden(canvas.image, f"flightsim_landing_{w}x{h}_{profile.value}", tmp_path)
    await replay.run_to(replay.recording.duration)
    assert replay.tester.app.state()["running"] is False
    assert len(replay.events) == 3


async def test_eink_route_and_waiting(tmp_path: Path) -> None:
    replay = SimReplay(FlightSimApp(FlightSimConfig()), "msfs")
    await replay.start()
    waiting = replay.tester.render(128, 64)
    assert_golden(waiting.image, "flightsim_waiting_128x64_matrix", tmp_path)
    await replay.run_to(350)
    ctx = replay.tester.render_context(792, 272, profile=RenderProfile.EINK)
    assert replay.tester.app.next_change(ctx) == (replay.now + timedelta(minutes=1)).replace(
        second=0, microsecond=0
    )
    eink = replay.tester.render(792, 272, profile=RenderProfile.EINK)
    colors = eink.image.getcolors(maxcolors=2)
    assert colors is not None
    assert {color for _, color in colors} <= {(255, 255, 255), (0, 0, 0)}
    assert_golden(eink.image, "flightsim_route_792x272_eink", tmp_path)


async def test_only_explicit_import_calls_simbrief(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    async def fetch(alias: str) -> SimBriefPlan:
        calls.append(alias)
        return SimBriefPlan(origin="EGJJ", destination="EGJB", route="PIXEL HUBSY")

    monkeypatch.setattr("pixelhub.apps.flightsim.app.import_latest", fetch)
    tester = AppTester(
        FlightSimApp(FlightSimConfig(simbrief_username="test-alias")),
        now=T0,
        data={SIM_BRIDGE: None},
    )
    await tester.start()
    assert calls == []
    await tester.action("import_simbrief")
    assert calls == ["test-alias"]
    assert tester.app.state()["progress"]["destination"] == "EGJB"
    assert "test-alias" not in str(tester.app.state())
    await tester.stop()


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        ("pfd", ("3980", "212", "208", "+0")),
        ("systems", ("216", "5.7")),
        ("radios", ("119.950", "118.900", "4621")),
    ],
)
async def test_compact_readings_preserve_significant_digits(
    page: Page, expected: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    replay = SimReplay(FlightSimApp(FlightSimConfig(default_page=page)), "msfs")
    await replay.start()
    await replay.run_to(350)
    canvas = Canvas(64, 32)
    draw = canvas.text
    labels = []

    def record(x: int, y: int, text: str, font: BitmapFont, color: RGB, **kwargs: Any) -> int:
        width = draw(x, y, text, font, color, **kwargs)
        if any(value in text for value in expected):
            if kwargs.get("align") == Align.RIGHT:
                assert width <= x <= canvas.width
            else:
                assert x + width <= canvas.width
        labels.append(text)
        return width

    monkeypatch.setattr(canvas, "text", record)
    replay.tester.app.render(canvas, replay.tester.render_context(64, 32))
    for value in expected:
        assert any(value in label for label in labels), (value, labels)


async def test_continuous_flight_measures_distance_from_observed_takeoff() -> None:
    takeoff = SimEvent(1, T0, Event(type="takeoff", lat=0, lon=0))
    tester = AppTester(FlightSimApp(FlightSimConfig()), now=T0, data={SIM_BRIDGE: None})
    await tester.start()
    for step in range(1, 11):
        now = T0 + timedelta(seconds=step)
        # One hundredth of a degree along the equator in ten 1-second samples.
        tester.now = now
        position = FlightTelemetry(lat=0, lon=step / 1000, altitude_ft=step * 10)
        tester.subscriptions[SIM_BRIDGE].set(
            SimState(
                "msfs",
                status=Stamped(Status(connected=True), T0, 0),
                telemetry=Stamped(position, now, step + 1),
                events=(takeoff,),
            )
        )
        await tester.app.update(UpdateContext(now, lambda: None, tester.preferences))
    assert tester.app.state()["progress"]["flown_nm"] == pytest.approx(0.6004, abs=0.001)
    await tester.stop()


def test_scoped_simbrief_import_is_explicit_and_uses_saved_display_alias(
    make_boot: Callable[..., BootConfig], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    async def fetch(alias: str) -> SimBriefPlan:
        calls.append(alias)
        return SimBriefPlan(origin="EGJJ", destination="EGJB", route="PIXEL HUBSY")

    monkeypatch.setattr("pixelhub.apps.flightsim.app.import_latest", fetch)
    with running(make_boot()) as client:
        providers = {item["id"]: item for item in client.get("/api/providers").json()["providers"]}
        assert "flightsim" in providers["vatsim"]["apps"]
        assert "flightsim" in providers["sim-bridge"]["apps"]
        target = client.post("/api/targets/virtual", json={"profile": "led-64x32"}).json()
        path = f"/api/targets/{target['id']}/apps/flightsim"
        assert client.put(
            f"{path}/config", json={"config": {"simbrief_username": "test-alias"}}
        ).is_success
        controls = client.get(f"{path}/actions").json()
        assert controls["inherited"] is False
        assert controls["actions"][0]["available"] is True
        assert not client.get("/api/apps/flightsim").json()["actions"][0]["available"]
        assert calls == []
        result = client.post(
            f"{path}/actions/import_simbrief",
            json={"inherited": False, "revision": controls["revision"]},
        )
        assert result.is_success, result.text
        assert calls == ["test-alias"]
        assert "test-alias" not in result.text


async def test_simulated_network_fallback_has_estimates_and_no_invented_instruments() -> None:
    network = VatsimFeed().simulated().sample(T0)
    tester = AppTester(
        FlightSimApp(FlightSimConfig(vatsim_cid=42, vatsim_callsign="OTHER")),
        now=T0,
        data={
            SIM_BRIDGE: None,
            VATSIM: snapshot(network, T0, simulated=True, stale_after=VatsimFeed.stale_after),
        },
    )
    await tester.start()
    state = tester.app.state()
    assert state["simulated"] is True
    assert state["source"] == "vatsim"
    assert state["callsign"] == "PIX214"
    assert state["progress"]["ete_source"] == "estimate"
    assert state["progress"]["ete_s"] > 0
    assert state["radios"] is None
    assert state["systems"] is None
    assert state["ias_kt"] is None
    tester.now += timedelta(minutes=4)
    await tester.app.update(UpdateContext(tester.now, lambda: None, tester.preferences))
    assert tester.app.state()["position"] is None
    await tester.stop()
