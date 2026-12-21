from __future__ import annotations

import zoneinfo
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.apps import timer_state as ts
from pixelhub.apps.timers import APP_ID, STORAGE_KEY, TimersApp, TimersConfig
from pixelhub.render import Canvas
from pixelhub.sdk import (
    ActionError,
    AppContext,
    AppEvent,
    AppStorage,
    Preferences,
    RenderContext,
    UpdateContext,
)
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

T0 = datetime(2026, 11, 28, 17, 0, 0, tzinfo=UTC)
PREFS = Preferences(timezone=zoneinfo.ZoneInfo("Europe/London"))


class Harness:
    """Saves settings (a new instance, started at once as the engine does) and runs actions on
    a fake clock. Instances share one storage, as the engine hands every instance the app's."""

    def __init__(self) -> None:
        self.events: list[AppEvent] = []
        self.app: TimersApp | None = None
        self.storage = AppStorage()

    def ctx(self, at: datetime, source: str = "start") -> AppContext:
        return AppContext(
            at,
            PREFS,
            lambda: None,
            _emit_event=self.events.append,
            app_id=APP_ID,
            storage=self.storage,
            source=source,
        )

    async def save(self, at: datetime, **config: Any) -> TimersApp:
        if self.app is not None:
            await self.app.stop()
        self.app = TimersApp(TimersConfig.model_validate(config))
        await self.app.start(self.ctx(at))
        return self.app

    async def act(self, at: datetime, *actions: str) -> None:
        assert self.app is not None
        for action in actions:
            await self.app.on_action(action, self.ctx(at, "api"))

    async def tick(self, at: datetime) -> None:
        assert self.app is not None
        await self.app.update(UpdateContext(at, lambda: None, PREFS))

    def view(self, at: datetime) -> ts.View:
        assert self.app is not None
        stored = ts.from_json(self.storage.get(STORAGE_KEY))
        state = ts.adopt(stored, self.app.config.plan())
        return ts.view(state, self.app.config.plan(), at)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


# -- actions ------------------------------------------------------------------------------------


async def test_start_pause_resume() -> None:
    h = Harness()
    await h.save(at(0), timer_minutes=10)
    await h.act(at(0), "start")
    assert h.view(at(90)).remaining == 510
    await h.act(at(120), "pause")
    assert h.view(at(400)).status == "paused"
    assert h.view(at(400)).remaining == 480  # frozen at the pause
    await h.act(at(500), "start")
    assert h.view(at(560)).remaining == 420  # resumed from 08:00
    assert h.view(at(980)).status == "finished"


async def test_saving_settings_keeps_a_running_timer() -> None:
    h = Harness()
    await h.save(at(0), timer_minutes=10)
    await h.act(at(0), "start")
    await h.save(at(60), timer_minutes=10, color="red", label="EGGS")
    assert h.view(at(120)).remaining == 480
    await h.save(at(120), timer_minutes=5)  # shorter: same elapsed
    assert h.view(at(120)).remaining == 180


async def test_a_restarted_app_carries_on_from_storage() -> None:
    h = Harness()
    app = await h.save(at(0), timer_minutes=10)
    await h.act(at(0), "start")
    await app.stop()
    await app.start(h.ctx(at(300)))
    assert h.view(at(300)).remaining == 300
    assert app.state()["status"] == "running"


async def test_reset() -> None:
    h = Harness()
    await h.save(at(0), timer_minutes=10)
    await h.act(at(0), "start")
    await h.act(at(300), "reset")
    assert h.view(at(900)).status == "stopped"
    assert h.view(at(900)).remaining == 600


async def test_start_after_finish_runs_again_and_pause_keeps_done() -> None:
    h = Harness()
    await h.save(at(0), timer_minutes=1)
    await h.act(at(0), "start")
    assert h.view(at(70)).status == "finished"
    assert h.view(at(70)).over == 10
    await h.act(at(80), "pause")
    assert h.view(at(90)).status == "finished"
    await h.act(at(100), "start")
    assert h.view(at(130)).remaining == 30


async def test_mode_change_starts_afresh() -> None:
    h = Harness()
    await h.save(at(0), timer_minutes=10)
    await h.act(at(0), "start")
    await h.save(at(100), mode="pomodoro")
    v = h.view(at(100))
    assert (v.status, v.kind, v.remaining) == ("stopped", "work", 25 * 60)


async def test_next_phase_skips_and_keeps_running() -> None:
    h = Harness()
    await h.save(at(0), mode="pomodoro")
    await h.act(at(0), "start")
    await h.act(at(60), "next")
    v = h.view(at(120))
    assert (v.status, v.kind, v.remaining) == ("running", "short", 4 * 60)
    await h.act(at(120), "pause", "next")
    v = h.view(at(500))
    assert (v.status, v.kind, v.remaining) == ("paused", "work", 25 * 60)


async def test_next_phase_is_only_for_pomodoro() -> None:
    h = Harness()
    app = await h.save(at(0))
    assert app.state()["can_skip"] is False
    with pytest.raises(ActionError):
        await h.act(at(0), "next")


async def test_availability_follows_the_status() -> None:
    h = Harness()
    app = await h.save(at(0))
    available = {a.id for a in app.manifest.actions if a.available(app.state())}
    assert available == {"start"}
    await h.act(at(0), "start")
    available = {a.id for a in app.manifest.actions if a.available(app.state())}
    assert available == {"pause", "reset"}


def test_old_configs_with_a_command_still_load() -> None:
    config = TimersConfig.model_validate({"command": "start", "timer_minutes": 3})
    assert config.timer_minutes == 3


def test_unreadable_stored_state_is_ignored() -> None:
    assert ts.from_json({"mode": "timer", "status": "running", "phase": 0, "elapsed": 0}) is None
    assert ts.from_json("nonsense") is None
    state = ts.TimerState("pomodoro", "running", 3, 0.0, T0)
    assert ts.from_json(ts.to_json(state)) == state


async def test_pomodoro_auto_advances_through_cycles() -> None:
    h = Harness()
    await h.save(at(0), mode="pomodoro", cycles=2)
    await h.act(at(0), "start")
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
    await h.save(at(0), mode="pomodoro", auto_advance=False)
    await h.act(at(0), "start")
    assert h.view(at(30 * 60)).status == "waiting"
    await h.act(at(40 * 60), "start")
    v = h.view(at(41 * 60))
    assert (v.status, v.kind, v.remaining) == ("running", "short", 4 * 60)


# -- events -------------------------------------------------------------------------------------


async def test_timer_finished_event_once() -> None:
    h = Harness()
    await h.save(at(0), timer_minutes=1, label="Eggs")
    await h.act(at(0), "start")
    for second in range(0, 70, 5):
        await h.tick(at(second))
    await h.save(at(70), timer_minutes=1, label="Eggs", color="red")
    await h.tick(at(75))
    assert [(e.kind, e.title, e.priority) for e in h.events] == [
        ("timer.finished", "EGGS DONE", 75)
    ]


async def test_events_are_not_raised_for_long_past_ends() -> None:
    h = Harness()
    await h.save(at(0), timer_minutes=1)
    await h.act(at(0), "start")
    await h.tick(at(3600))  # first look an hour later (e.g. after a pause in updates)
    assert h.events == []


async def test_pomodoro_phase_events() -> None:
    h = Harness()
    await h.save(at(0), mode="pomodoro", work_minutes=1, short_break_minutes=1)
    await h.act(at(0), "start")
    for second in range(0, 130, 10):
        await h.tick(at(second))
    assert [(e.kind, e.title) for e in h.events] == [
        ("pomodoro.phase", "SHORT BREAK"),
        ("pomodoro.phase", "BACK TO FOCUS"),
    ]


async def test_state_reports_the_view() -> None:
    h = Harness()
    app = await h.save(at(0), timer_minutes=10)
    await h.act(at(0), "start")
    await h.tick(at(30))
    state = app.state()
    assert (state["status"], state["remaining_s"], state["can_pause"]) == ("running", 570, True)


# -- goldens ------------------------------------------------------------------------------------


def render(app: TimersApp, width: int, height: int, now: datetime) -> Canvas:
    canvas = Canvas(width, height)
    app.render(canvas, RenderContext(now, width, height, 100, lambda: None, PREFS))
    return canvas


@pytest.mark.parametrize(
    ("name", "setup", "now_s"),
    [
        ("timer_ready", ({}, []), 0),
        ("timer_running", ({}, ["start"]), 201),
        ("timer_paused", ({}, ["start", "pause"]), 202),
        ("timer_done", ({}, ["start"]), 665),
        ("pomodoro_focus", ({"mode": "pomodoro"}, ["start"]), 63 * 60 + 10),
        ("pomodoro_break", ({"mode": "pomodoro"}, ["start"]), 27 * 60),
        ("pomodoro_waiting", ({"mode": "pomodoro", "auto_advance": False}, ["start"]), 27 * 60),
    ],
)
@pytest.mark.parametrize("size", [(128, 64), (64, 32)])
async def test_timers_golden(
    tmp_path: Path,
    name: str,
    setup: tuple[dict[str, Any], list[str]],
    now_s: int,
    size: tuple[int, int],
) -> None:
    width, height = size
    config, actions = setup
    h = Harness()
    await h.save(at(0), **config)
    for i, action in enumerate(actions):
        await h.act(at(now_s - 1 if i else 0), action)
    assert h.app is not None
    assert_golden(
        render(h.app, width, height, at(now_s)).image, f"timers_{name}_{width}x{height}", tmp_path
    )
