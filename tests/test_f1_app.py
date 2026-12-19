"""Formula 1 app: every screen and state at 128x64 and 64x32 (season pages from recorded
Jolpica responses, replays of the bundled race), playback timing, sync delay and
speed on an injected clock, live-timing login states and app events."""

from __future__ import annotations

import dataclasses
import zoneinfo
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from pixelhub.apps.f1 import transport
from pixelhub.apps.f1.app import F1App
from pixelhub.apps.f1.config import F1Config
from pixelhub.providers.f1.jolpica import parse_season
from pixelhub.providers.f1.openf1 import OpenF1AuthError, SessionSpec, recorded_session
from pixelhub.sdk import Preferences, UpdateContext
from pixelhub.sdk.events import AppEvent
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden

FIXTURES = Path(__file__).resolve().parent / "fixtures"
NOW = datetime(2026, 11, 26, 18, 30, 4, tzinfo=UTC)
"""Thursday before the Qatar weekend (round 22)."""
LONDON = Preferences(timezone=zoneinfo.ZoneInfo("Europe/London"))
SIZES = ((128, 64), (64, 32))
YEAR = timedelta(days=365)
REC, CARS = recorded_session()
SC = REC.offset(datetime(2026, 11, 22, 4, 34, 26, tzinfo=UTC))
FINISH = REC.offset(datetime(2026, 11, 22, 5, 31, 25, tzinfo=UTC))


def text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def season() -> Any:
    return parse_season(
        text("jolpica_schedule.json"),
        text("jolpica_driverstandings.json"),
        text("jolpica_constructorstandings.json"),
        text("jolpica_last_results.json"),
    )


def replay_data() -> dict[str, object]:
    return {
        "jolpica": snapshot(season(), NOW),
        "openf1": snapshot(REC, NOW, simulated=True, stale_after=YEAR),
        "openf1-cars": snapshot(CARS, NOW, simulated=True, stale_after=YEAR),
    }


async def started(
    config: F1Config,
    data: Mapping[str, object],
    secrets: Mapping[str, str] | None = None,
    actions: Sequence[str] = (),
) -> AppTester:
    tester = AppTester(F1App(config), now=NOW, preferences=LONDON, data=data, secrets=secrets or {})
    await tester.start()
    for action in actions:
        await tester.action(action)
    return tester


PLAY = ("play",)


def slot_time(at: datetime, slot: int, slots: int, seconds: int = 10) -> datetime:
    """The first moment at or after ``at`` when page slot ``slot`` of ``slots`` shows."""
    k = int(at.timestamp() // seconds)
    return datetime.fromtimestamp((k + (slot - k) % slots) * seconds, UTC) + timedelta(
        microseconds=at.microsecond
    )


# -- season screens ------------------------------------------------------------------------

SEASON_PAGES = [
    ("countdown", 0),
    ("timetable", 0),
    ("drivers", 0),
    ("drivers", 1),
    ("constructors", 0),
    ("result", 0),
    ("map", 0),
]


@pytest.mark.parametrize(("screen", "page"), SEASON_PAGES)
@pytest.mark.parametrize(("width", "height"), SIZES)
async def test_season_screens(
    tmp_path: Path, screen: str, page: int, width: int, height: int
) -> None:
    tester = await started(F1Config(), {"jolpica": snapshot(season(), NOW - timedelta(minutes=5))})
    plugin = tester.app
    assert isinstance(plugin, F1App)
    pages = plugin._season_pages(season(), NOW)
    index = pages.index((screen, page))  # type: ignore[arg-type]
    at = slot_time(NOW, index, len(pages))
    canvas = tester.render(width, height, now=at)
    assert_golden(canvas.image, f"f1_{screen}{page or ''}_{width}x{height}", tmp_path)


async def test_countdown_during_a_session_and_stale(tmp_path: Path) -> None:
    fp1 = datetime(2026, 11, 27, 13, 50, tzinfo=UTC)
    tester = AppTester(
        F1App(F1Config(screens=["countdown"])),
        now=fp1,
        preferences=LONDON,
        data={"jolpica": snapshot(season(), fp1 - timedelta(hours=8))},
    )
    await tester.start()
    assert_golden(tester.render(128, 64).image, "f1_countdown_onnow_stale_128x64", tmp_path)


async def test_compact_timetable_keeps_the_next_session_in_view(tmp_path: Path) -> None:
    saturday = datetime(2026, 11, 28, 21, 0, tzinfo=UTC)
    tester = AppTester(
        F1App(F1Config(screens=["timetable"])),
        now=saturday,
        preferences=LONDON,
        data={"jolpica": season()},
    )
    await tester.start()
    assert_golden(tester.render(64, 32).image, "f1_timetable_race_next_64x32", tmp_path)


@pytest.mark.parametrize(("state", "data"), [("waiting", None), ("error", TimeoutError("x"))])
async def test_season_without_data(tmp_path: Path, state: str, data: object) -> None:
    tester = await started(F1Config(), {"jolpica": data})
    assert_golden(tester.render(128, 64).image, f"f1_season_{state}_128x64", tmp_path)


async def test_season_over(tmp_path: Path) -> None:
    after = datetime(2026, 12, 20, tzinfo=UTC)
    tester = AppTester(
        F1App(F1Config(screens=["countdown", "timetable", "map"])),
        now=after,
        preferences=LONDON,
        data={"jolpica": season()},
    )
    await tester.start()
    assert_golden(tester.render(128, 64).image, "f1_season_over_128x64", tmp_path)


# -- replay screens ------------------------------------------------------------------------

REPLAY_MOMENTS = [
    ("grid", 20.0, 0),
    ("racing", REC.start + 500, 0),
    ("map", REC.start + 500, 1),
    ("sccard", SC + 3, 0),
    ("sc", SC + 120, 0),
    ("finishcard", FINISH + 2, 0),
    ("finished", FINISH + 40, 0),
    ("finishedmap", FINISH + 40, 1),
]


@pytest.mark.parametrize(("name", "t", "slot"), REPLAY_MOMENTS)
@pytest.mark.parametrize("size", SIZES)
async def test_replay_screens(
    tmp_path: Path, name: str, t: float, slot: int, size: tuple[int, int]
) -> None:
    width, height = size
    tester = await started(F1Config(map_every=1), replay_data(), actions=PLAY)
    # Playback started at NOW (the data was ready), so wall time NOW + t shows offset t;
    # page slots move that by under 10 s (cards show on every slot).
    at = NOW + timedelta(seconds=t)
    if "card" not in name:
        at = slot_time(at, slot, 2)
    canvas = tester.render(width, height, now=at)
    assert_golden(canvas.image, f"f1_replay_{name}_{width}x{height}", tmp_path)


async def test_replay_top_five_to_leader_paused(tmp_path: Path) -> None:
    tester = await started(
        F1Config(rows="top", gap="leader", map_every=0), replay_data(), actions=PLAY
    )
    plugin = tester.app
    assert isinstance(plugin, F1App)
    # Pause 40 minutes in: the frozen position no longer moves.
    later = NOW + timedelta(minutes=40)
    tester.now = later
    await tester.action("pause")
    canvas = tester.render(128, 64, now=later + timedelta(hours=1))
    assert_golden(canvas.image, "f1_replay_paused_top_128x64", tmp_path)
    assert plugin.state()["session"]["lap"] == 22  # 40 minutes in, under the safety car


async def test_replay_loading_and_failed(tmp_path: Path) -> None:
    tester = await started(F1Config(), {"jolpica": season(), "openf1": None}, actions=PLAY)
    assert_golden(tester.render(128, 64).image, "f1_replay_waiting_128x64", tmp_path)
    assert_golden(tester.render(64, 32).image, "f1_replay_waiting_64x32", tmp_path)
    tester = await started(
        F1Config(), {"jolpica": season(), "openf1": OSError("no route")}, actions=PLAY
    )
    assert_golden(tester.render(64, 32).image, "f1_replay_error_64x32", tmp_path)


async def test_replay_waits_for_a_positive_sync_delay(tmp_path: Path) -> None:
    sync = ("delay_up_10",) * 3
    tester = await started(F1Config(), replay_data(), actions=(*PLAY, *sync))
    canvas = tester.render(128, 64, now=NOW + timedelta(seconds=12))
    assert_golden(canvas.image, "f1_replay_delay_128x64", tmp_path)


# -- live timing (paid) --------------------------------------------------------------------


async def test_live_without_login_says_what_is_needed(tmp_path: Path) -> None:
    tester = await started(F1Config(live_timing=True), {"jolpica": season()})
    assert "openf1-live" not in tester.subscriptions
    assert_golden(tester.render(128, 64).image, "f1_live_nologin_128x64", tmp_path)
    assert_golden(tester.render(64, 32).image, "f1_live_nologin_64x32", tmp_path)
    plugin = tester.app
    assert plugin.health().status == "degraded"
    assert plugin.state()["live_timing"]["requires_paid_subscription"] is True


async def test_live_rejected_login(tmp_path: Path) -> None:
    secrets = {"openf1_username": "me@example.com", "openf1_password": "nope"}
    data = {"jolpica": season(), "openf1-live": OpenF1AuthError("OpenF1 login rejected")}
    tester = await started(F1Config(live_timing=True), data, secrets)
    assert "openf1-live" in tester.subscriptions
    assert_golden(tester.render(64, 32).image, "f1_live_rejected_64x32", tmp_path)
    assert tester.app.state()["live_timing"]["problem"] == "LOGIN REJECTED"
    assert "nope" not in str(tester.app.state())


async def test_live_board_during_a_session(tmp_path: Path) -> None:
    secrets = {"openf1_username": "me@example.com", "openf1_password": "pw"}
    live = dataclasses.replace(REC, origin=NOW - timedelta(seconds=SC + 60))
    data = {
        "jolpica": season(),
        "openf1-live": snapshot(live, NOW - timedelta(seconds=5), stale_after=timedelta(minutes=1)),
    }
    tester = await started(F1Config(live_timing=True), data, secrets)
    canvas = tester.render(128, 64, now=slot_time(NOW, 0, 5))
    assert_golden(canvas.image, "f1_live_sc_128x64", tmp_path)
    state = tester.app.state()
    assert state["session"]["live"] is True
    assert state["session"]["track_status"] == "sc"


# -- playback timing -----------------------------------------------------------------------


SESSION = F1Config().spec.params


def playing_at(now: datetime) -> transport.Transport:
    return transport.play(transport.stopped(SESSION), REC, now).anchor(now)


def test_delay_change_shifts_without_reanchoring() -> None:
    first = playing_at(NOW)
    at = NOW + timedelta(minutes=10)
    assert first.position(REC, at) == pytest.approx(600)
    later = transport.with_delay(first, 8)
    assert later.anchor_wall == first.anchor_wall
    assert later.position(REC, at) == pytest.approx(592)
    assert transport.with_delay(first, 10_000).delay == transport.MAX_DELAY


def test_speed_change_continues_from_here() -> None:
    first = playing_at(NOW)
    at = NOW + timedelta(seconds=100)
    fast = transport.with_speed(first, 1, REC, at)
    assert fast.speed == 2
    assert fast.position(REC, at) == pytest.approx(100)
    assert fast.position(REC, at + timedelta(seconds=10)) == pytest.approx(120)
    assert transport.with_speed(first, -1, REC, at) == first  # already the slowest


def test_pause_resume_restart_and_stop() -> None:
    playing = transport.play(transport.stopped(SESSION), REC, NOW)
    assert playing.pending  # until the data is in
    assert playing.position(REC, NOW + timedelta(hours=1)) == 0
    playing = transport.with_speed(playing.anchor(NOW), 1, REC, NOW)
    playing = transport.with_speed(playing, 1, REC, NOW)  # 5x
    at = NOW + timedelta(seconds=60)
    paused = transport.pause(playing, REC, at)
    assert paused.position(REC, at + timedelta(hours=1)) == pytest.approx(300)
    resumed = transport.play(paused, REC, at + YEAR)
    assert resumed.position(REC, at + YEAR + timedelta(seconds=2)) == pytest.approx(310)
    restarted = transport.restart(resumed, REC, at)
    assert restarted.anchor(at).position(REC, at) == 0
    stopped = transport.stop(resumed, REC, at)
    assert (stopped.state, stopped.speed) == ("stopped", 5)  # the speed is kept
    other = transport.adopt(resumed, F1Config(replay_season=2025).spec.params)
    assert other.state == "stopped"  # a different session starts afresh
    assert transport.from_json(transport.to_json(resumed)) == resumed


def test_speed_change_before_the_data_is_cached_keeps_the_place() -> None:
    first = playing_at(NOW)
    at = NOW + timedelta(seconds=100)
    fast = transport.with_speed(first, 1, None, at)
    assert fast.position(REC, at) == pytest.approx(100)


def test_negative_delay_leads_and_the_end_holds() -> None:
    early = transport.with_delay(transport.play(transport.stopped(SESSION), REC, NOW), -30)
    assert early.anchor(NOW).position(REC, NOW) == pytest.approx(30)
    assert early.anchor(NOW).position(REC, NOW + YEAR) == REC.end


async def test_replay_actions_and_their_availability() -> None:
    tester = await started(F1Config(), replay_data())
    offered = {a.id for a in tester.app.manifest.actions if a.available(tester.app.state())}
    assert offered == {"play"}
    assert "openf1" not in tester.subscriptions  # nothing is downloaded until play
    await tester.action("play")
    offered = {a.id for a in tester.app.manifest.actions if a.available(tester.app.state())}
    assert {"pause", "faster", "stop", "delay_up_1"} <= offered
    assert "play" not in offered
    await tester.action("stop")
    assert tester.subscriptions["openf1"].closed


async def test_the_replay_survives_a_restart() -> None:
    tester = await started(F1Config(), replay_data(), actions=PLAY)
    await tester.stop()
    tester.app = F1App(F1Config(gap="leader"))  # a settings change: a new instance
    tester.now = NOW + timedelta(minutes=10)
    await tester.start()
    assert tester.app.state()["playback"]["state"] == "playing"
    assert tester.app.state()["session"]["time"] == REC.time(600).isoformat()


def test_old_configs_with_playback_fields_still_load() -> None:
    old = {"playback": "playing", "speed": 10, "delay_s": 5, "gap": "leader"}
    assert F1Config.model_validate(old).gap == "leader"


def test_config_validation_and_spec() -> None:
    with pytest.raises(ValueError, match="replay_season"):
        F1Config(replay_round=3)
    assert F1Config(replay_season=2025, replay_round=3, replay_session="sprint").spec == (
        SessionSpec(2025, 3, "Sprint")
    )
    schema = F1Config.model_json_schema()
    assert schema["properties"]["screens"]["uniqueItems"] is True
    assert "PAID" in schema["properties"]["live_timing"]["description"]


# -- events --------------------------------------------------------------------------------


async def test_events_for_safety_car_finish_and_sessions() -> None:
    events: list[AppEvent] = []
    tester = AppTester(
        F1App(F1Config(session_alert_minutes=10)),
        now=NOW,
        preferences=LONDON,
        data=replay_data(),
    )
    context = tester.context

    def with_events() -> Any:
        return dataclasses.replace(context(), _emit_event=events.append, app_id="f1")

    tester.context = with_events  # type: ignore[method-assign]
    await tester.start()
    for action in ("play", "faster", "faster", "faster", "faster", "faster"):  # 60x
        await tester.action(action)
    plugin = tester.app
    for minute in range(5):
        tester.now = NOW + timedelta(minutes=minute)
        await plugin.update(update_context(tester))
    kinds = [e.kind for e in events]
    assert kinds == ["f1.safety_car", "f1.finish"]
    assert events[1].title == "VER WINS"
    assert all(e.source == "f1" for e in events)
    # FP1 starts 13:30 on Friday: announced ten minutes before, once.
    events.clear()
    for minute in (0, 1, 2):
        tester.now = datetime(2026, 11, 27, 13, 21 + minute, tzinfo=UTC)
        await plugin.update(update_context(tester))
    assert [(e.kind, e.title) for e in events] == [("f1.session_start", "FP1 STARTS")]


def update_context(tester: AppTester) -> UpdateContext:
    return UpdateContext(tester.now, lambda: None, tester.preferences)
