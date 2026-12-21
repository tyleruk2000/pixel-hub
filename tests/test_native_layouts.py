"""Native layouts use the complete display and hold still on sleeping panels."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.apps import BUILTIN_APPS
from pixelhub.apps.alert import AlertApp, AlertContent
from pixelhub.apps.animations import SCENES, AnimationsApp, AnimationsConfig, Scene
from pixelhub.apps.f1.app import F1App
from pixelhub.apps.f1.config import SCREENS, F1Config, Screen
from pixelhub.apps.feed import FeedConfig
from pixelhub.apps.message import MessageApp, MessageConfig
from pixelhub.apps.metar import MetarApp, MetarConfig
from pixelhub.apps.testpattern import TestPatternApp as PatternApp
from pixelhub.apps.testpattern import TestPatternConfig as PatternConfig
from pixelhub.apps.tfl import TflApp, TflConfig
from pixelhub.apps.timers import TimersApp, TimersConfig
from pixelhub.apps.world_clocks import WorldClocksApp, WorldClocksConfig
from pixelhub.devices.profiles import parse_profile
from pixelhub.sdk import InputEvent, NoConfig, RenderProfile
from pixelhub.sdk.page import apply_burn_in_shift, burn_in_offset
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden
from tests.test_data_apps import LONDON, NOW, reports
from tests.test_f1_app import NOW as RACE_AT
from tests.test_f1_app import PLAY, REC, SC, replay_data, slot_time
from tests.test_f1_app import started as start_race
from tests.test_feed_app import FEED
from tests.test_feed_app import started as start_feed
from tests.test_hires_apps import REFERENCE, assert_paper
from tests.test_tfl import AT, bus, status
from tests.test_tiles_app import ENERGY
from tests.test_tiles_app import app as tiles_app
from tests.test_tiles_app import started as start_tiles

if TYPE_CHECKING:
    from pathlib import Path

    from pixelhub.sdk import AppPlugin

CASES = (
    "feed",
    "tiles",
    "world",
    "timer",
    "message",
    "alert",
    "pattern",
    "animation",
    "tfl",
    "arrival",
    "metar",
    "f1",
    "replay",
)


async def example(case: str) -> AppTester:
    if case == "feed":
        return await start_feed(FeedConfig(source="news"), FEED)
    if case == "tiles":
        return await start_tiles(tiles_app(ENERGY))
    return await _local_or_transport(case)


async def _local_or_transport(case: str) -> AppTester:
    now = NOW.replace(second=0, microsecond=0)
    app: AppPlugin[Any]
    data: dict[str, object] = {}
    if case == "world":
        app = WorldClocksApp(WorldClocksConfig(home=1))
    elif case == "timer":
        app = TimersApp(TimersConfig(mode="pomodoro"))
    elif case == "message":
        app = MessageApp(MessageConfig(page_1="Welcome|home", border="corners"))
    elif case == "alert":
        app = AlertApp(
            NoConfig(),
            lambda: AlertContent("Timers", "Break finished", "Next focus session · 25 min", "high"),
        )
    elif case == "pattern":
        app = PatternApp(PatternConfig())
    elif case == "animation":
        app = AnimationsApp(AnimationsConfig(animation="starfield", clock="center"))
    elif case == "tfl":
        now = AT.replace(second=0)
        app = TflApp(TflConfig())
        data = {"tfl-status": snapshot(status(), now)}
    elif case == "arrival":
        now = AT.replace(second=0)
        app = TflApp(TflConfig(show_status=False, stops=["490014585N"]))
        data = {"tfl-arrivals": snapshot(bus(), now)}
    elif case == "metar":
        app = MetarApp(MetarConfig(stations=["EGLL"], show_taf=False))
        data = {"aviationweather": snapshot(reports(), now)}
    else:
        now = RACE_AT.replace(second=0)
        app = F1App(F1Config(screens=["countdown"], map_every=0))
        data = replay_data()
    tester = AppTester(app, now=now, preferences=LONDON, data=data)
    await tester.start()
    if case == "timer":
        await tester.action("start")
        tester.now += timedelta(minutes=8)
    elif case == "replay":
        await tester.action("play")
        tester.now += timedelta(minutes=10)
    return tester


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("size", sorted(REFERENCE))
async def test_native_pages(tmp_path: Path, case: str, size: str) -> None:
    tester = await example(case)
    w, h, profile = REFERENCE[size]
    assert profile in tester.app.manifest.profiles
    image = tester.render(w, h, profile=profile).image
    if profile is RenderProfile.EINK:
        assert_paper(image)
        next_at = tester.app.next_change(tester.render_context(w, h, profile=profile))
        assert next_at is not None
        assert next_at > tester.now
        later = tester.render(w, h, tester.now + timedelta(seconds=53), profile=profile).image
        assert image.tobytes() == later.tobytes()
    assert_golden(image, f"native_{case}_{size}", tmp_path)


@pytest.mark.parametrize("scene", SCENES[1:])
@pytest.mark.parametrize("size", ["eink_792x272", "colour_800x480"])
async def test_screensaver_prints(tmp_path: Path, scene: Scene, size: str) -> None:
    app = AnimationsApp(AnimationsConfig(animation=scene))
    tester = AppTester(app, now=NOW)
    await tester.start()
    w, h, profile = REFERENCE[size]
    frame = tester.render(w, h, profile=profile).image
    later = tester.render(w, h, NOW + timedelta(seconds=2), profile=profile).image
    if profile is RenderProfile.EINK:
        assert_paper(frame)
        assert frame.tobytes() == later.tobytes()
    else:
        assert frame.tobytes() != later.tobytes()
    assert_golden(frame, f"native_scene_{scene}_{size}", tmp_path)


@pytest.mark.parametrize("screen", SCREENS[1:])
@pytest.mark.parametrize("size", ["eink_792x272", "colour_240x536"])
async def test_f1_weekend(tmp_path: Path, screen: Screen, size: str) -> None:
    tester = await start_race(F1Config(screens=[screen]), replay_data())
    w, h, profile = REFERENCE[size]
    frame = tester.render(w, h, profile=profile).image
    if profile is RenderProfile.EINK:
        assert_paper(frame)
    assert_golden(frame, f"native_weekend_{screen}_{size}", tmp_path)


@pytest.mark.parametrize("card", [True, False])
async def test_race_map_and_card(tmp_path: Path, *, card: bool) -> None:
    tester = await start_race(F1Config(map_every=1), replay_data(), actions=PLAY)
    at = (
        RACE_AT + timedelta(seconds=SC + 3)
        if card
        else slot_time(RACE_AT + timedelta(seconds=REC.start + 500), 1, 2)
    )
    frame = tester.render(800, 480, at, profile=RenderProfile.COLOUR).image
    name = "card" if card else "map"
    assert_golden(frame, f"native_race_{name}_colour_800x480", tmp_path)


async def test_colour_steps_still_leave_paper_on_the_observation(tmp_path: Path) -> None:
    now = NOW - timedelta(seconds=NOW.timestamp() % (12 * 60))
    tester = AppTester(
        MetarApp(MetarConfig(stations=["EGLL"])),
        now=now,
        data={"aviationweather": snapshot(reports(), now)},
    )
    await tester.start()
    lcd = RenderProfile.COLOUR
    paper = RenderProfile.EINK
    observation = tester.render(800, 480, profile=lcd).image
    printout = tester.render(792, 272, profile=paper).image
    assert tester.app.on_input(InputEvent("next"))
    forecast = tester.render(800, 480, profile=lcd).image
    assert forecast.tobytes() != observation.tobytes()
    assert_golden(forecast, "native_taf_colour_800x480", tmp_path)
    assert tester.render(792, 272, profile=paper).image.tobytes() == printout.tobytes()
    assert tester.app.on_input(InputEvent("previous"))
    assert tester.render(800, 480, profile=lcd).image.tobytes() == observation.tobytes()
    assert not tester.app.on_input(InputEvent("select"))


async def test_timer_wakes_at_end_even_between_minute_ticks() -> None:
    tester = AppTester(TimersApp(TimersConfig(timer_minutes=0.25)), now=NOW)
    await tester.start()
    await tester.action("start")
    ctx = tester.render_context(792, 272, profile=RenderProfile.EINK)
    assert tester.app.next_change(ctx) == NOW + timedelta(seconds=15)
    assert (
        tester.app.next_change(tester.render_context(800, 480, profile=RenderProfile.COLOUR))
        is None
    )


async def test_colour_reuses_an_animation_exposure(monkeypatch: pytest.MonkeyPatch) -> None:
    app = AnimationsApp(AnimationsConfig(animation="plasma", fps=5))
    tester = AppTester(app, now=NOW)
    await tester.start()
    first = tester.render(240, 536, profile=RenderProfile.COLOUR).image

    def fail(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Repeated colour frame should come from the cache")

    monkeypatch.setattr("pixelhub.apps.animations.native_frame", fail)
    second = tester.render(
        240, 536, NOW + timedelta(milliseconds=40), profile=RenderProfile.COLOUR
    ).image
    assert first.tobytes() == second.tobytes()


def test_all_builtins_declare_native_pages() -> None:
    missing = [
        app.manifest.id
        for app in BUILTIN_APPS
        if not {RenderProfile.MATRIX, RenderProfile.COLOUR, RenderProfile.EINK}.issubset(
            app.manifest.profiles
        )
    ]
    assert missing == []


@pytest.mark.parametrize("case", [c for c in CASES if c != "pattern"])
async def test_oled_content_uses_the_shared_burn_in_shift(case: str) -> None:
    tester = await example(case)
    profile = RenderProfile.COLOUR
    caps = parse_profile("amoled-240x536").capabilities
    at = tester.now
    ctx = tester.render_context(240, 536, at, profile=profile, capabilities=caps)
    if burn_in_offset(ctx) == (0, 0):
        at += timedelta(minutes=1)
        ctx = tester.render_context(240, 536, at, profile=profile, capabilities=caps)
    expected = tester.render(240, 536, at, profile=profile)
    apply_burn_in_shift(expected, ctx)
    shifted = tester.render(240, 536, at, profile=profile, capabilities=caps)
    assert shifted.to_bytes() == expected.to_bytes()
