"""iRacing app: every page at matrix, colour and e-paper sizes from the bundled
recording, flag decoding against the SDK's documented bits, fuel and relative maths,
units and the events the owner's triggers listen to."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from pixelhub.apps.iracing import IRacingApp
from pixelhub.apps.iracing.config import IRacingConfig, Page
from pixelhub.apps.iracing.model import (
    Flag,
    FuelTracker,
    ShiftLights,
    flag_state,
    fuel_plan,
    lap_time,
    relative,
    short_name,
    standings,
)
from pixelhub.integrations.simbridge.feed import SIM_BRIDGE
from pixelhub.integrations.simbridge.protocol import (
    IRacingCar,
    IRacingSession,
    IRacingStandings,
    IRacingTelemetry,
)
from pixelhub.sdk import Preferences, RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden
from tests.simreplay import SimReplay

ON_TRACK = 150.0
"""Lap 14 of 16, P5 in class, 4.6 l of fuel after two measured laps."""
YELLOW_ONSET = 52.5
IN_STALL = 205.0
SIZES = (
    ((128, 64), RenderProfile.MATRIX),
    ((64, 32), RenderProfile.MATRIX),
    ((800, 480), RenderProfile.COLOUR),
)


async def replay(
    offset: float, config: IRacingConfig | None = None, preferences: Preferences | None = None
) -> SimReplay:
    r = SimReplay(IRacingApp(config or IRacingConfig()), "iracing", preferences)
    await r.start()
    await r.run_to(offset)
    return r


@pytest.mark.parametrize("page", ["dash", "timing", "relative", "standings", "fuel", "session"])
async def test_pages(page: Page, tmp_path: Path) -> None:
    r = await replay(IN_STALL if page == "fuel" else ON_TRACK, IRacingConfig(pages=[page]))
    for (w, h), profile in SIZES:
        canvas = r.tester.render(w, h, profile=profile)
        assert_golden(canvas.image, f"iracing_{page}_{w}x{h}_{profile.value}", tmp_path)


async def test_wide_lcd_dash_and_eink_summary(tmp_path: Path) -> None:
    r = await replay(ON_TRACK)
    assert_golden(
        r.tester.render(792, 272, profile=RenderProfile.COLOUR).image,
        "iracing_dash_792x272_colour",
        tmp_path,
    )
    eink = r.tester.render(800, 480, profile=RenderProfile.EINK)
    assert_golden(eink.image, "iracing_summary_800x480_eink", tmp_path)
    ctx = r.tester.render_context(800, 480, profile=RenderProfile.EINK)
    assert r.tester.app.next_change(ctx) == (r.now + timedelta(minutes=1)).replace(
        second=0, microsecond=0
    )


async def test_flag_card_then_dash_with_the_flag_rule(tmp_path: Path) -> None:
    r = await replay(YELLOW_ONSET + 1)
    assert [e.kind for e in r.events if e.kind != "iracing.on_track"][-1] == "iracing.flag_yellow"
    assert_golden(r.tester.render(128, 64).image, "iracing_card_yellow_128x64", tmp_path)
    later = r.tester.render(128, 64, r.now + timedelta(seconds=4))
    assert later.get_pixel(64, 4) == flag_state(int(Flag.YELLOW)).colour
    no_cards = await replay(YELLOW_ONSET + 1, IRacingConfig(flag_cards=False))
    assert no_cards.tester.render(128, 64).get_pixel(64, 4) == flag_state(0x8).colour


async def test_idle_after_the_sim_closes(tmp_path: Path) -> None:
    r = await replay(0.0)
    assert_golden(r.tester.render(128, 64).image, "iracing_idle_none_128x64", tmp_path)
    await r.run_to(r.recording.duration - 2)
    for (w, h), profile in SIZES:
        assert_golden(
            r.tester.render(w, h, profile=profile).image,
            f"iracing_idle_{w}x{h}_{profile.value}",
            tmp_path,
        )
    state = r.tester.app.state()
    assert state["running"] is False
    assert state["last_session"]["track"] == "Road Atlanta"
    assert state["last_session"]["ended_at"] is not None
    stored = r.tester.storage.get("summary")
    assert isinstance(stored, dict)
    assert stored["laps"] == 16


async def test_events_for_the_triggers() -> None:
    r = await replay(0.0)
    await r.run_to(r.recording.duration)
    kinds = [e.kind for e in r.events if e.kind != "iracing.on_track"]
    assert kinds == [
        "iracing.session_start",
        "iracing.flag_yellow",
        "iracing.flag_white",
        "iracing.checkered",
    ]
    on_track = [e for e in r.events if e.kind == "iracing.on_track"]
    assert len(on_track) > 400
    assert {e.dedupe_key for e in on_track} == {"iracing:on_track"}
    assert on_track[0].hold_s == 30
    assert r.events[0].title == "Race at Road Atlanta"


async def test_imperial_units_and_dash_while_driving() -> None:
    r = await replay(ON_TRACK, preferences=Preferences(units="imperial"))
    tel = r.recording.at_offset(ON_TRACK, r.now).telemetry
    assert tel is not None
    app = r.tester.app
    assert isinstance(app, IRacingApp)
    view = app._view(r.tester.render_context(128, 64))
    assert view is not None
    assert view.units.speed_label == "MPH"
    assert view.units.fuel_label == "GAL"
    assert view.units.speed(tel.value.speed_mps) == round(tel.value.speed_mps * 2.236936)
    assert {
        app.page(r.tester.render_context(128, 64, r.now + timedelta(seconds=s)), view)
        for s in range(0, 60, 7)
    } == {"dash"}
    rotating = await replay(ON_TRACK, IRacingConfig(rotate_while_driving=True, page_seconds=3))
    rapp = rotating.tester.app
    assert isinstance(rapp, IRacingApp)
    pages = {
        rapp.page(
            rotating.tester.render_context(128, 64, rotating.now + timedelta(seconds=s)), view
        )
        for s in range(0, 18, 3)
    }
    assert pages == {"dash", "timing", "relative", "standings", "fuel", "session"}


# -- maths ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("bits", "key"),
    [
        (0x0004, "green"),
        (0x0008 | 0x0100, "yellow"),
        (0x0020 | 0x0004, "blue"),
        (0x0002, "white"),
        (0x0001 | 0x0002, "checkered"),
        (0x010000 | 0x0004, "black"),
        (0x100000, "meatball"),
        (0x4000 | 0x8000, "caution"),
        (0x0010, "red"),
        (0x020000 | 0x010000, "black"),
        (0x10000000 | 0x40000, "none"),  # start lights and "servicible" are not flags
        (0, "none"),
    ],
)
def test_flag_bits_follow_irsdk_flags(bits: int, key: str) -> None:
    assert flag_state(bits).key == key


def test_flag_values_match_the_sdk() -> None:
    assert (Flag.CHECKERED, Flag.WHITE, Flag.GREEN, Flag.YELLOW) == (0x1, 0x2, 0x4, 0x8)
    assert (Flag.BLUE, Flag.YELLOW_WAVING, Flag.CAUTION, Flag.CAUTION_WAVING) == (
        0x20,
        0x100,
        0x4000,
        0x8000,
    )
    assert (Flag.BLACK, Flag.DISQUALIFY, Flag.REPAIR) == (0x10000, 0x20000, 0x100000)


def test_fuel_is_measured_per_lap_and_pit_laps_are_skipped() -> None:
    tracker = FuelTracker()
    for lap, fuel in ((10, 30.0), (11, 27.0), (12, 24.2), (13, 21.0)):
        tracker.feed(lap, fuel)
    assert tracker.laps == pytest.approx([2.8, 3.2])
    tracker.feed(13, 50.0)  # refuelled in the pits
    tracker.feed(14, 48.0)  # that lap does not count
    tracker.feed(15, 45.0)
    assert tracker.laps == pytest.approx([2.8, 3.2, 3.0])
    tel = IRacingTelemetry(
        speed_mps=0,
        gear=0,
        rpm=0,
        fuel_l=9.0,
        lap=16,
        lap_completed=15,
        lap_dist_pct=0.5,
        session_laps_remain=5,
    )
    plan = fuel_plan(tel, tracker)
    assert plan.per_lap_l == pytest.approx(3.0)
    assert plan.laps_left == pytest.approx(3.0)
    assert plan.laps_to_go == pytest.approx(4.5)
    assert plan.to_finish_l == pytest.approx(4.5)
    assert fuel_plan(tel, FuelTracker()).laps_left is None  # nothing measured, nothing shown


def test_shift_lights_and_formatting() -> None:
    session = IRacingSession(
        shift_first_rpm=7000, shift_rpm=8800, shift_last_rpm=9000, shift_blink_rpm=9200
    )
    lights = ShiftLights.of(session)
    assert lights is not None
    assert [lights.lit(rpm, 10) for rpm in (6000, 7000, 8000, 9000)] == [0, 1, 5, 10]
    assert lights.shift_now(8800)
    assert not lights.blinking(9100)
    assert lights.blinking(9200)
    assert ShiftLights.of(IRacingSession()) is None
    assert (lap_time(83.8), lap_time(41.35), lap_time(None)) == ("1:23.800", "41.350", None)
    assert short_name("Sam Carter") == "S. Carter"


def test_relative_when_player_has_left_the_track() -> None:
    me = IRacingCar(car_idx=0, est_time_s=3, best_lap_s=90, track_surface=-1)
    session = IRacingSession(player_car_idx=me.car_idx)
    assert relative(session, IRacingStandings(cars=(me,)), None) == []


def test_missing_leader_time_does_not_promote_the_next_car() -> None:
    leader = IRacingCar(car_idx=1, position=1)
    second = IRacingCar(car_idx=2, position=2, f2_time_s=7.3)
    cars = IRacingStandings(cars=(leader, second))
    assert [row.gap_s for row in standings(None, cars, class_only=False)] == [None, None]


def test_relative_wraps_around_the_lap() -> None:
    r = SimReplay(IRacingApp(IRacingConfig()), "iracing")
    state = r.recording.at_offset(ON_TRACK, r.now)
    session, cars, tel = state.session, state.standings, state.telemetry
    assert session
    assert cars
    assert tel
    rows = relative(session.value, cars.value, tel.value)
    assert len(rows) == 7
    me = [row.is_player for row in rows].index(True)
    gaps = [row.gap_s for row in rows]
    assert gaps[me] == 0.0
    assert all(g is not None and g > 0 for g in gaps[:me])
    assert all(g is not None and g < 0 for g in gaps[me + 1 :])
    best = tel.value.lap_best_s or 0
    assert all(abs(g or 0) <= best / 2 for g in gaps)


async def test_simulation_is_preserved_on_offline_restart(tmp_path: Path) -> None:
    r = await replay(ON_TRACK)
    stored = r.tester.storage.get("summary")
    assert isinstance(stored, dict)
    assert stored["simulated"] is True
    offline = AppTester(
        IRacingApp(IRacingConfig()), r.now, data={SIM_BRIDGE: None}, storage=r.tester.storage
    )
    await offline.start()
    assert offline.app.state()["last_session"]["simulated"] is True
    assert offline.app.state()["last_session"]["ended_at"] is None
    for size, profile in [
        ((792, 272), RenderProfile.EINK),
        ((272, 792), RenderProfile.EINK),
        ((128, 64), RenderProfile.MATRIX),
    ]:
        image = offline.render(*size, profile=profile).image
        assert_golden(image, f"iracing_restored_{size[0]}x{size[1]}_{profile.value}", tmp_path)
    await offline.stop()
    del stored["simulated"]
    offline.storage.set("summary", stored)
    await offline.start()
    assert offline.app.state()["last_session"]["track"] == stored["track"]
    assert offline.app.state()["last_session"]["simulated"] is None


async def test_yellow_flag_keeps_simulation_visible_across_profiles(tmp_path: Path) -> None:
    r = await replay(YELLOW_ONSET + 1)
    for size, profile in [((64, 32), RenderProfile.MATRIX), ((800, 480), RenderProfile.COLOUR)]:
        image = r.tester.render(*size, profile=profile).image
        assert_golden(image, f"iracing_yellow_{size[0]}x{size[1]}_{profile.value}", tmp_path)


async def test_disconnect_records_one_end_time_and_new_session_clears_it() -> None:
    r = await replay(ON_TRACK)
    sub = r.tester.subscriptions[SIM_BRIDGE]
    previous = sub.snapshot
    assert previous is not None
    sub.set(None)
    later = r.now + timedelta(seconds=5)
    await r.tester.app.update(UpdateContext(later, lambda: None))
    stored = r.tester.storage.get("summary")
    assert isinstance(stored, dict)
    assert stored["ended_at"] == later.isoformat()
    await r.tester.app.update(UpdateContext(later + timedelta(minutes=5), lambda: None))
    assert r.tester.storage.get("summary") == stored
    restart = later + timedelta(minutes=6)
    sub.set(snapshot(previous.value, restart, simulated=False))
    await r.tester.app.update(UpdateContext(restart, lambda: None))
    assert r.tester.app.state()["last_session"]["ended_at"] is None
    assert r.tester.app.state()["last_session"]["simulated"] is False
