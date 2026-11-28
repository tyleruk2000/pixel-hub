from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from pixelhub.engine.tasks import cancel_and_wait
from pixelhub.scheduler import Plan, Scheduler, Step
from tests.fakes import T0, FakeClock, settle

APPS = ("clock", "testpattern", "weather")


def plan(**overrides: object) -> Plan:
    fields: dict[str, object] = {
        "available": APPS,
        "selected": "clock",
        "rotation": False,
        "playlist": (),
    }
    fields.update(overrides)
    return Plan(**fields)  # type: ignore[arg-type]


class Recorder:
    def __init__(self) -> None:
        self.switches: list[tuple[str, str]] = []

    def __call__(self, app: str, reason: str) -> None:
        self.switches.append((app, reason))


def make(p: Plan, clock: FakeClock | None = None) -> tuple[Scheduler, FakeClock, Recorder]:
    clock = clock or FakeClock()
    recorder = Recorder()
    return Scheduler(p, clock=clock, idle_app="clock", on_switch=recorder), clock, recorder


def test_manual_selection_and_fallbacks() -> None:
    scheduler, _, recorder = make(plan(selected="weather"))
    assert (scheduler.active, scheduler.status().mode) == ("weather", "manual")
    scheduler.set_plan(plan(selected="weather", available=("testpattern",)))
    assert scheduler.active == "testpattern"  # selected app disabled: first available
    scheduler.set_plan(plan(available=()))
    assert (scheduler.active, scheduler.status().mode) == ("clock", "idle")
    assert recorder.switches == [
        ("testpattern", "settings changed"),
        ("clock", "settings changed"),
    ]


async def test_rotation_steps_through_available_apps() -> None:
    playlist = (Step("clock", 10), Step("weather", 5), Step("testpattern", 20))
    scheduler, clock, recorder = make(
        plan(rotation=True, playlist=playlist, available=("clock", "testpattern"))
    )
    task = asyncio.create_task(scheduler.run())
    await settle()
    status = scheduler.status()
    assert (status.active, status.mode, status.playlist_index) == ("clock", "rotation", 0)
    assert status.next_change_at == T0 + timedelta(seconds=10)
    await clock.advance(9.9)
    assert scheduler.active == "clock"
    await clock.advance(0.1)
    assert scheduler.active == "testpattern"  # weather is not available: skipped
    assert scheduler.status().playlist_index == 2
    await clock.advance(20)
    assert scheduler.active == "clock"
    assert recorder.switches == [("testpattern", "rotation"), ("clock", "rotation")]
    await cancel_and_wait(task)


async def test_no_busy_waiting_when_nothing_is_scheduled() -> None:
    scheduler, clock, _ = make(plan())
    task = asyncio.create_task(scheduler.run())
    await settle()
    assert clock.deadlines == []  # manual mode sleeps on its wake event only
    scheduler.set_plan(plan(rotation=True, playlist=(Step("clock", 30), Step("weather", 30))))
    await settle()
    assert clock.deadlines == [T0 + timedelta(seconds=30)]
    await cancel_and_wait(task)


async def test_playlist_edit_keeps_what_is_showing() -> None:
    first = (Step("clock", 10), Step("testpattern", 10))
    scheduler, clock, _ = make(plan(rotation=True, playlist=first))
    task = asyncio.create_task(scheduler.run())
    await clock.advance(10)
    assert scheduler.active == "testpattern"
    scheduler.set_plan(plan(rotation=True, playlist=(Step("testpattern", 10), Step("clock", 10))))
    assert scheduler.active == "testpattern"
    assert scheduler.status().playlist_index == 0
    await clock.advance(10)
    assert scheduler.active == "clock"
    await cancel_and_wait(task)


async def test_override_returns_to_previous_app_and_pauses_rotation() -> None:
    playlist = (Step("clock", 10), Step("weather", 10))
    scheduler, clock, recorder = make(plan(rotation=True, playlist=playlist))
    task = asyncio.create_task(scheduler.run())
    await clock.advance(4)
    override = scheduler.override("testpattern", 30, "test pattern")
    assert override.until == T0 + timedelta(seconds=34)
    status = scheduler.status()
    assert (status.active, status.mode, status.next_change_at) == (
        "testpattern",
        "override",
        override.until,
    )
    await clock.advance(29)
    assert scheduler.active == "testpattern"
    await clock.advance(1)
    assert scheduler.active == "clock"  # back where it was, with a fresh dwell
    assert scheduler.status().next_change_at == T0 + timedelta(seconds=44)
    assert recorder.switches == [("testpattern", "test pattern"), ("clock", "override ended")]
    await cancel_and_wait(task)


def test_override_can_be_cancelled() -> None:
    scheduler, _, recorder = make(plan(selected="weather"))
    with pytest.raises(ValueError, match="positive"):
        scheduler.override("testpattern", 0, "x")
    scheduler.override("testpattern", 60, "test pattern")
    assert scheduler.clear_override() is True
    assert scheduler.clear_override() is False
    assert scheduler.active == "weather"
    assert recorder.switches[-1] == ("weather", "override cancelled")
