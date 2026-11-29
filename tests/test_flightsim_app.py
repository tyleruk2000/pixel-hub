"""Run all flight simulator pages and automation from the bundled bridge recording."""

from datetime import timedelta
from pathlib import Path

import pytest

from pixelhub.apps.flightsim import FlightSimApp
from pixelhub.apps.flightsim.config import FlightSimConfig, Page
from pixelhub.integrations.simbridge.feed import SIM_BRIDGE
from pixelhub.providers.simbrief import SimBriefPlan
from pixelhub.sdk import RenderProfile
from pixelhub.sdk.testing import AppTester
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
    for w, h, profile in SIZES:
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
