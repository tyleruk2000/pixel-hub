from __future__ import annotations

import zoneinfo
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.apps import timer_state as ts
from pixelhub.apps.timers import APP_ID, TimersApp, TimersConfig
from pixelhub.render import Canvas
from pixelhub.sdk import AppContext, AppEvent, Preferences, RenderContext, UpdateContext
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

T0 = datetime(2026, 11, 28, 17, 0, 0, tzinfo=UTC)
PREFS = Preferences(timezone=zoneinfo.ZoneInfo("Europe/London"))


@pytest.fixture(autouse=True)
def _fresh_state() -> Iterator[None]:
    ts.forget(APP_ID)
    yield
    ts.forget(APP_ID)


class Harness:
    """Saves settings (a new instance, started at once as the engine does) on a fake clock."""

    def __init__(self) -> None:
        self.events: list[AppEvent] = []
        self.app: TimersApp | None = None

    async def save(self, at: datetime, **config: Any) -> TimersApp:
        if self.app is not None:
            await self.app.stop()
        self.app = TimersApp(TimersConfig.model_validate(config))
        await self.app.start(
            AppContext(at, PREFS, lambda: None, _emit_event=self.events.append, app_id=APP_ID)
        )
        return self.app

    async def tick(self, at: datetime) -> None:
        assert self.app is not None
        await self.app.update(UpdateContext(at, lambda: None, PREFS))

    def view(self, at: datetime) -> ts.View:
        assert self.app is not None
        state = ts.load(APP_ID)
        assert state is not None
        return ts.view(state, self.app.config.plan(), at)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


# -- state machine across settings saves --------------------------------------------------------


async def test_start_pause_resume_across_saves() -> None:
    h = Harness()
    await h.save(at(0), command="start", timer_minutes=10)
    assert h.view(at(90)).remaining == 510
    await h.save(at(120), command="pause", timer_minutes=10)
    assert h.view(at(400)).status == "paused"
    assert h.view(at(400)).remaining == 480  # frozen at the pause
    await h.save(at(500), command="start", timer_minutes=10)
    assert h.view(at(560)).remaining == 420  # resumed from 08:00
    assert h.view(at(980)).status == "finished"


async def test_saving_other_settings_keeps_a_running_timer() -> None:
    h = Harness()
    await h.save(at(0), command="start", timer_minutes=10)
    await h.save(at(60), command="start", timer_minutes=10, color="red", label="EGGS")
    assert h.view(at(120)).remaining == 480
    await h.save(at(120), command="start", timer_minutes=5)  # shorter: same elapsed
    assert h.view(at(120)).remaining == 180


async def test_engine_restarting_the_same_instance_changes_nothing() -> None:
    h = Harness()
    app = await h.save(at(0), command="restart", timer_minutes=10)
    await app.stop()
    await app.start(AppContext(at(300), PREFS, lambda: None, app_id=APP_ID))
    assert h.view(at(300)).remaining == 300  # not restarted by the rotation coming back


async def test_restart_and_stop() -> None:
    h = Harness()
    await h.save(at(0), command="start", timer_minutes=10)
    await h.save(at(200), command="restart", timer_minutes=10)
    assert h.view(at(200)).remaining == 600
    await h.save(at(300), command="stop", timer_minutes=10)
    assert h.view(at(900)).status == "stopped"
    assert h.view(at(900)).remaining == 600


async def test_start_after_finish_runs_again_but_pause_keeps_done() -> None:
    h = Harness()
    await h.save(at(0), command="start", timer_minutes=1)
    assert h.view(at(70)).status == "finished"
    assert h.view(at(70)).over == 10
    await h.save(at(80), command="pause", timer_minutes=1)
    assert h.view(at(90)).status == "finished"
    await h.save(at(100), command="start", timer_minutes=1)
    assert h.view(at(130)).remaining == 30


async def test_first_start_after_boot_runs_from_full_time() -> None:
    h = Harness()
    await h.save(at(0), command="pause", timer_minutes=10)
    assert (h.view(at(50)).status, h.view(at(50)).remaining) == ("paused", 600)


async def test_mode_change_starts_afresh() -> None:
    h = Harness()
    await h.save(at(0), command="start", timer_minutes=10)
    await h.save(at(100), command="start", mode="pomodoro")
    v = h.view(at(100))
    assert (v.kind, v.remaining) == ("work", 25 * 60)


async def test_pomodoro_auto_advances_through_cycles() -> None:
    h = Harness()
    await h.save(at(0), command="start", mode="pomodoro", cycles=2)
    minute = 60
    expected = [
        (24 * minute, "work"),
        (26 * minute, "short"),
        (31 * minute, "work"),
        (56 * minute, "long"),  # after the second focus phase
        (71 * minute, "work"),  # a new cycle
    ]
    for when, kind in expected:
        assert h.view(at(when)).kind == kind, when
    # A day later it is still exactly on the schedule (cycle = 25+5+25+15 = 70 min).
    assert h.view(at(70 * minute * 20 + 26 * minute)).kind == "short"


async def test_pomodoro_without_auto_advance_waits_for_start() -> None:
    h = Harness()
    await h.save(at(0), command="start", mode="pomodoro", auto_advance=False)
    assert h.view(at(30 * 60)).status == "waiting"
    await h.save(at(40 * 60), command="start", mode="pomodoro", auto_advance=False)
    v = h.view(at(41 * 60))
    assert (v.status, v.kind, v.remaining) == ("running", "short", 4 * 60)


# -- events -------------------------------------------------------------------------------------


async def test_timer_finished_event_once() -> None:
    h = Harness()
    await h.save(at(0), command="start", timer_minutes=1, label="Eggs")
    for second in range(0, 70, 5):
        await h.tick(at(second))
    await h.save(at(70), command="start", timer_minutes=1, label="Eggs", color="red")
    await h.tick(at(75))
    assert [(e.kind, e.title, e.priority) for e in h.events] == [
        ("timer.finished", "EGGS DONE", 75)
    ]


async def test_events_are_not_raised_for_long_past_ends() -> None:
    h = Harness()
    await h.save(at(0), command="start", timer_minutes=1)
    await h.tick(at(3600))  # first look an hour later (e.g. after a pause in updates)
    assert h.events == []


async def test_pomodoro_phase_events() -> None:
    h = Harness()
    await h.save(at(0), command="start", mode="pomodoro", work_minutes=1, short_break_minutes=1)
    for second in range(0, 130, 10):
        await h.tick(at(second))
    assert [(e.kind, e.title) for e in h.events] == [
        ("pomodoro.phase", "SHORT BREAK"),
        ("pomodoro.phase", "BACK TO FOCUS"),
    ]


async def test_state_reports_the_view() -> None:
    h = Harness()
    app = await h.save(at(0), command="start", timer_minutes=10)
    await h.tick(at(30))
    state = app.state()
    assert (state["status"], state["remaining_s"], state["command"]) == ("running", 570, "start")


# -- goldens ------------------------------------------------------------------------------------


def render(app: TimersApp, width: int, height: int, now: datetime) -> Canvas:
    canvas = Canvas(width, height)
    app.render(canvas, RenderContext(now, width, height, 100, lambda: None, PREFS))
    return canvas


@pytest.mark.parametrize(
    ("name", "saves", "now_s"),
    [
        ("timer_ready", [{"command": "stop"}], 0),
        ("timer_running", [{"command": "start"}], 201),
        ("timer_paused", [{"command": "start"}, {"command": "pause"}], 202),
        ("timer_done", [{"command": "start"}], 665),
        ("pomodoro_focus", [{"command": "start", "mode": "pomodoro"}], 63 * 60 + 10),
        ("pomodoro_break", [{"command": "start", "mode": "pomodoro"}], 27 * 60),
        (
            "pomodoro_waiting",
            [{"command": "start", "mode": "pomodoro", "auto_advance": False}],
            27 * 60,
        ),
    ],
)
@pytest.mark.parametrize("size", [(128, 64), (64, 32)])
async def test_timers_golden(
    tmp_path: Path,
    name: str,
    saves: list[dict[str, Any]],
    now_s: int,
    size: tuple[int, int],
) -> None:
    width, height = size
    h = Harness()
    for i, config in enumerate(saves):
        await h.save(at(now_s - 1 if i else 0), **config)
    assert h.app is not None
    assert_golden(
        render(h.app, width, height, at(now_s)).image, f"timers_{name}_{width}x{height}", tmp_path
    )
