"""The scheduler's layers with a fake clock: default and playlists, rules, pins, night
mode, diagnostics, event interruptions and the brightness schedule."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from pixelhub.apps.weather import WeatherApp, WeatherConfig
from pixelhub.engine.tasks import cancel_and_wait
from pixelhub.providers.openmeteo import SimulatedForecast
from pixelhub.scheduler import ALERT_APP, AutomationSettings, Pin, Plan, Scheduler
from pixelhub.scheduler.solar import sun_times
from pixelhub.sdk import Location, Preferences, UpdateContext
from pixelhub.sdk.events import AppEvent
from pixelhub.sdk.testing import AppTester, snapshot
from tests.fakes import T0, FakeClock, settle

APPS = ("clock", "testpattern", "weather")
LONDON = ZoneInfo("Europe/London")
# T0 is Saturday 2026-11-28 12:00:00.3 UTC, which is 12:00 in London (GMT).


def automation(**fields: Any) -> AutomationSettings:
    return AutomationSettings.model_validate(fields)


def playlist(
    *items: tuple[str, int], pid: str = "default", name: str = "Default"
) -> dict[str, Any]:
    return {
        "id": pid,
        "name": name,
        "items": [{"app": app, "duration_s": seconds} for app, seconds in items],
    }


def rotating(*items: tuple[str, int], **fields: Any) -> AutomationSettings:
    """A default playlist in rotation."""
    return automation(
        playlists=[playlist(*items)], default={"kind": "playlist", "playlist": "default"}, **fields
    )


def plan(settings: AutomationSettings | None = None, **fields: Any) -> Plan:
    values: dict[str, Any] = {"available": APPS, "timezone": LONDON}
    values.update(fields)
    return Plan(automation=settings or AutomationSettings(), **values)


class Recorder:
    def __init__(self) -> None:
        self.switches: list[tuple[str, str]] = []
        self.brightness: list[int] = []

    def __call__(self, app: str, reason: str) -> None:
        self.switches.append((app, reason))


def make(p: Plan, clock: FakeClock | None = None) -> tuple[Scheduler, FakeClock, Recorder]:
    clock = clock or FakeClock()
    recorder = Recorder()
    scheduler = Scheduler(
        p,
        clock=clock,
        idle_app="clock",
        on_switch=recorder,
        on_brightness=recorder.brightness.append,
    )
    return scheduler, clock, recorder


def rule(
    rule_id: str, start: str, end: str, target: dict[str, str], **fields: Any
) -> dict[str, Any]:
    base = {"id": rule_id, "name": rule_id.title(), "start": start, "end": end, "target": target}
    return base | fields


def event(title: str = "Aircraft overhead", **fields: Any) -> AppEvent:
    values: dict[str, Any] = {"source": "weather", "kind": "overhead", "title": title}
    values.update(fields)
    return AppEvent.model_validate(values)


TRIGGER = {"id": "t", "name": "Weather", "hold_s": 20, "cooldown_s": 0, "debounce_s": 0}


async def running(scheduler: Scheduler) -> asyncio.Task[None]:
    task = asyncio.create_task(scheduler.run())
    await settle()
    return task


# -- default, fallbacks and playlists ---------------------------------------------------


def test_default_app_and_fallbacks() -> None:
    settings = automation(default={"kind": "app", "app": "weather"})
    scheduler, _, recorder = make(plan(settings))
    status = scheduler.status()
    assert (status.active, status.mode, status.reason.label) == ("weather", "default", "Default")
    scheduler.set_plan(plan(settings, available=("testpattern",)))
    assert (scheduler.active, scheduler.status().mode) == ("testpattern", "idle")
    assert scheduler.status().reason.label == "Nothing scheduled"
    scheduler.set_plan(plan(settings, available=()))
    assert (scheduler.active, scheduler.status().mode) == ("clock", "idle")
    assert recorder.switches == [
        ("testpattern", "Nothing scheduled"),
        ("clock", "Nothing scheduled"),
    ]


async def test_rotation_steps_through_available_apps() -> None:
    settings = rotating(("clock", 10), ("weather", 5), ("testpattern", 20))
    scheduler, clock, recorder = make(plan(settings, available=("clock", "testpattern")))
    task = await running(scheduler)
    status = scheduler.status()
    assert (status.active, status.mode, status.playlist_index) == ("clock", "default", 0)
    assert (status.playlist, status.reason.label) == ("default", "Default: Default")
    assert status.next_change_at == T0 + timedelta(seconds=10)
    assert status.next_app == "testpattern"  # weather is not available: skipped
    await clock.advance(9.9)
    assert scheduler.active == "clock"
    await clock.advance(0.1)
    assert scheduler.active == "testpattern"
    assert scheduler.status().playlist_index == 2
    await clock.advance(20)
    assert scheduler.active == "clock"
    assert [app for app, _ in recorder.switches] == ["testpattern", "clock"]
    await cancel_and_wait(task)


async def test_no_busy_waiting_when_nothing_is_scheduled() -> None:
    scheduler, clock, _ = make(plan())
    task = await running(scheduler)
    assert clock.deadlines == []  # a fixed app sleeps on its wake event only
    scheduler.set_plan(plan(rotating(("clock", 30), ("weather", 30))))
    await settle()
    assert clock.deadlines == [T0 + timedelta(seconds=30)]
    await cancel_and_wait(task)


async def test_playlist_edit_keeps_what_is_showing() -> None:
    scheduler, clock, _ = make(plan(rotating(("clock", 10), ("testpattern", 10))))
    task = await running(scheduler)
    await clock.advance(10)
    assert scheduler.active == "testpattern"
    scheduler.set_plan(plan(rotating(("testpattern", 10), ("clock", 10))))
    assert scheduler.active == "testpattern"
    assert scheduler.status().playlist_index == 0
    await clock.advance(10)
    assert scheduler.active == "clock"
    await cancel_and_wait(task)


# -- schedule rules and pins ------------------------------------------------------------


async def test_rule_takes_over_at_its_start_and_hands_back_at_its_end() -> None:
    settings = rotating(
        ("clock", 30),
        rules=[rule("lunch", "12:01", "12:03", {"kind": "app", "app": "weather"}, days=["sat"])],
    )
    scheduler, clock, recorder = make(plan(settings))
    task = await running(scheduler)
    assert scheduler.status().next_change_at == datetime(2026, 11, 28, 12, 0, 30, 300000, UTC)
    await clock.advance(59.7)  # 12:01:00
    status = scheduler.status()
    assert (status.active, status.mode, status.rule) == ("weather", "schedule", "lunch")
    assert status.reason.label == "Schedule: Lunch"
    assert status.next_change_at == datetime(2026, 11, 28, 12, 3, tzinfo=UTC)
    await clock.advance(120)
    assert (scheduler.active, scheduler.status().mode) == ("clock", "default")
    assert recorder.switches == [("weather", "Schedule: Lunch"), ("clock", "Default: Default")]
    await cancel_and_wait(task)


def test_first_matching_rule_wins_and_unusable_rules_are_skipped() -> None:
    every_day = {"start": "00:00", "end": "00:00"}  # 24 hours
    settings = automation(
        playlists=[playlist(("testpattern", 10), pid="morning", name="Morning")],
        rules=[
            rule("off", **every_day, target={"kind": "app", "app": "weather"}, enabled=False),
            rule("gone", **every_day, target={"kind": "app", "app": "uninstalled"}),
            rule("pl", **every_day, target={"kind": "playlist", "playlist": "morning"}),
            rule("late", **every_day, target={"kind": "app", "app": "weather"}),
        ],
    )
    scheduler, _, _ = make(plan(settings))
    assert (scheduler.active, scheduler.status().rule) == ("testpattern", "pl")
    scheduler.set_plan(plan(settings, available=("clock", "weather")))  # playlist has nothing
    assert (scheduler.active, scheduler.status().rule) == ("weather", "late")


async def test_pin_lasts_until_the_next_schedule_boundary() -> None:
    settings = automation(rules=[rule("pm", "13:00", "14:00", {"kind": "app", "app": "weather"})])
    scheduler, clock, _ = make(plan(settings))
    task = await running(scheduler)
    until = scheduler.pin_boundary()
    assert until == datetime(2026, 11, 28, 13, 0, tzinfo=UTC)
    scheduler.set_plan(plan(settings, pin=Pin("testpattern", until)))
    status = scheduler.status()
    assert (status.active, status.mode, status.reason.label) == ("testpattern", "pin", "Pinned")
    assert status.next_change_at == until
    await clock.advance(3600)
    assert (scheduler.active, scheduler.status().mode) == ("weather", "schedule")
    await cancel_and_wait(task)


def test_pin_without_rules_lasts_until_resumed() -> None:
    scheduler, _, _ = make(plan())
    assert scheduler.pin_boundary() is None
    scheduler.set_plan(plan(pin=Pin("weather", None)))
    assert (scheduler.active, scheduler.status().pin) == ("weather", Pin("weather", None))
    scheduler.set_plan(plan())
    assert scheduler.active == "clock"


# -- night mode and brightness ----------------------------------------------------------


async def test_night_mode_shows_the_quiet_app_dimmed() -> None:
    night = {"enabled": True, "start": "12:01", "end": "12:02", "brightness": 15, "app": "clock"}
    settings = automation(default={"kind": "app", "app": "weather"}, night=night)
    scheduler, clock, recorder = make(plan(settings, brightness=70))
    task = await running(scheduler)
    assert (scheduler.active, scheduler.brightness, scheduler.status().night) == (
        "weather",
        70,
        False,
    )
    assert scheduler.pin_boundary() == datetime(2026, 11, 28, 12, 1, tzinfo=UTC)
    await clock.advance(59.7)
    status = scheduler.status()
    assert (status.active, status.mode, status.night, status.brightness) == (
        "clock",
        "night",
        True,
        15,
    )
    await clock.advance(60)
    assert (scheduler.active, scheduler.brightness) == ("weather", 70)
    assert recorder.brightness == [15, 70]
    await cancel_and_wait(task)


async def test_brightness_schedule_wakes_at_each_step() -> None:
    points = [{"time": "12:30", "brightness": 40}, {"time": "07:00", "brightness": 90}]
    settings = automation(brightness={"enabled": True, "points": points})
    scheduler, clock, recorder = make(plan(settings, brightness=100))
    task = await running(scheduler)
    assert scheduler.brightness == 90
    assert clock.deadlines == [datetime(2026, 11, 28, 12, 30, tzinfo=UTC)]
    await clock.advance(1800)
    assert scheduler.brightness == 40
    assert recorder.brightness == [40]
    assert recorder.switches == []  # brightness steps never switch apps
    await cancel_and_wait(task)


def test_sun_points_without_a_location_leave_the_display_brightness() -> None:
    settings = automation(brightness={"enabled": True})  # sunrise 80 %, sunset+30 15 %
    scheduler, _, _ = make(plan(settings, brightness=55))
    assert scheduler.brightness == 55


# -- diagnostics ------------------------------------------------------------------------


async def test_override_returns_to_previous_app_and_pauses_rotation() -> None:
    scheduler, clock, recorder = make(plan(rotating(("clock", 10), ("weather", 10))))
    task = await running(scheduler)
    await clock.advance(4)
    override = scheduler.override("testpattern", 30, "test pattern")
    assert override.until == T0 + timedelta(seconds=34)
    status = scheduler.status()
    assert (status.active, status.mode, status.next_change_at) == (
        "testpattern",
        "override",
        override.until,
    )
    assert (status.reason.label, status.reason.returns_to) == ("Diagnostics: test pattern", "clock")
    await clock.advance(29)
    assert scheduler.active == "testpattern"
    await clock.advance(1)
    assert scheduler.active == "clock"  # back where it was, with a fresh dwell
    assert scheduler.status().next_change_at == T0 + timedelta(seconds=44)
    assert recorder.switches == [
        ("testpattern", "Diagnostics: test pattern"),
        ("clock", "Default: Default"),
    ]
    await cancel_and_wait(task)


def test_override_can_be_cancelled() -> None:
    scheduler, _, recorder = make(plan(automation(default={"kind": "app", "app": "weather"})))
    with pytest.raises(ValueError, match="positive"):
        scheduler.override("testpattern", 0, "x")
    scheduler.override("testpattern", 60, "test pattern")
    assert scheduler.clear_override() is True
    assert scheduler.clear_override() is False
    assert scheduler.active == "weather"
    assert recorder.switches[-1] == ("weather", "Default")


# -- event interruptions ----------------------------------------------------------------


async def test_event_interrupts_and_returns_to_the_rotation() -> None:
    settings = rotating(("clock", 10), ("testpattern", 10), triggers=[TRIGGER])
    scheduler, clock, recorder = make(plan(settings))
    task = await running(scheduler)
    await clock.advance(6)
    result = scheduler.submit(event())
    assert result.outcome == "shown"
    status = scheduler.status()
    assert (status.active, status.mode) == ("weather", "event")
    assert status.reason.label == "Event: Aircraft overhead"
    assert status.reason.returns_to == "clock"
    assert status.next_change_at == T0 + timedelta(seconds=26)
    assert status.playlist_index == 0  # what it returns to
    await clock.advance(20)
    assert scheduler.active == "clock"
    assert scheduler.status().next_change_at == T0 + timedelta(seconds=36)  # full dwell again
    assert recorder.switches == [
        ("weather", "Event: Aircraft overhead"),
        ("clock", "Default: Default"),
    ]
    await cancel_and_wait(task)


async def test_after_an_event_the_display_follows_the_schedule_as_it_is_now() -> None:
    settings = automation(
        triggers=[TRIGGER],
        rules=[rule("noon", "12:00", "12:01", {"kind": "app", "app": "testpattern"})],
    )
    scheduler, clock, _ = make(plan(settings))
    task = await running(scheduler)
    assert scheduler.active == "testpattern"
    scheduler.submit(event(hold_s=120))
    assert scheduler.status().reason.returns_to == "testpattern"
    await clock.advance(60)  # the rule ended underneath
    assert scheduler.status().reason.returns_to == "clock"
    await clock.advance(60)
    assert (scheduler.active, scheduler.status().mode) == ("clock", "default")
    await cancel_and_wait(task)


def test_alert_screen_when_the_app_cannot_be_shown() -> None:
    settings = automation(triggers=[TRIGGER])
    scheduler, _, _ = make(plan(settings, available=("clock",)))
    scheduler.submit(event())
    assert scheduler.active == ALERT_APP
    scheduler.set_plan(plan(automation(triggers=[{**TRIGGER, "action": {"kind": "alert"}}])))
    assert scheduler.active == ALERT_APP


async def test_events_wait_for_diagnostics_unless_critical() -> None:
    scheduler, clock, _ = make(plan(automation(triggers=[TRIGGER])))
    scheduler.override("testpattern", 10, "test pattern")
    assert scheduler.submit(event(hold_s=60)).outcome == "queued"
    assert scheduler.active == "testpattern"
    assert scheduler.submit(event("Fire", priority="critical")).outcome == "shown"
    status = scheduler.status()
    assert (status.active, status.mode, status.reason.label) == ("weather", "event", "Event: Fire")
    assert status.next_app == "weather"  # the queued event follows
    assert scheduler.dismiss() is True
    assert scheduler.active == "testpattern"  # diagnostics resume
    await clock.advance(10)
    scheduler.clear_override()  # (already over: no run loop here, so this refreshes)
    assert scheduler.active == "weather"
    assert scheduler.status().reason.label == "Event: Aircraft overhead"
    assert scheduler.status().reason.until == T0 + timedelta(seconds=60)


def test_night_mode_keeps_events_quiet_unless_critical() -> None:
    night = {"enabled": True, "start": "11:00", "end": "13:00", "brightness": None}
    scheduler, _, _ = make(plan(automation(triggers=[TRIGGER], night=night)))
    assert scheduler.submit(event()).outcome == "quiet"
    assert scheduler.active == "clock"
    assert scheduler.submit(event("Smoke", priority=95)).outcome == "shown"
    loud = automation(triggers=[{**TRIGGER, "suppress_at_night": False}], night=night)
    scheduler.set_plan(plan(loud))
    assert scheduler.submit(event("Train")).outcome == "queued"  # behind the critical one


def test_choosing_an_app_drops_non_critical_interruptions() -> None:
    scheduler, _, _ = make(plan(automation(triggers=[TRIGGER])))
    scheduler.submit(event())
    scheduler.dismiss_all()
    scheduler.set_plan(plan(automation(triggers=[TRIGGER]), pin=Pin("testpattern", None)))
    assert scheduler.active == "testpattern"
    scheduler.submit(event("Fire", priority="critical"))
    scheduler.dismiss_all()
    scheduler.set_plan(scheduler.plan)
    assert scheduler.active == "weather"  # critical stays
    assert scheduler.dismiss() is True
    assert scheduler.dismiss() is False


async def test_solar_conditions_wake_and_switch_at_sunset() -> None:

    london = Location("London", 51.5, -0.13)
    sunset = sun_times(T0.date(), london.latitude, london.longitude).sunset
    assert sunset
    rules = [
        rule("sun", "00:00", "00:00", {"kind": "app", "app": "weather"}, sun="day"),
        rule("dark", "14:00", "06:00", {"kind": "app", "app": "testpattern"}, sun="night"),
    ]
    specs = automation(rules=rules, triggers=[TRIGGER | {"sun": "night"}])
    scheduler, clock, _ = make(plan(specs, location=london))
    task = await running(scheduler)
    try:
        assert scheduler.active == "weather"
        assert scheduler.pin_boundary() == sunset
        assert scheduler.status().reason.until == sunset
        assert scheduler.submit(event()).outcome == "unmatched"
        await clock.advance((sunset - T0).total_seconds())
        assert scheduler.active == "testpattern"
        assert scheduler.status().rule == "dark"
        assert scheduler.submit(event()).outcome == "shown"
        assert scheduler.dismiss()
        assert scheduler.active == "testpattern"
        scheduler.set_plan(plan(specs))
        assert scheduler.active == "clock"
        assert scheduler.submit(event()).outcome == "unmatched"
    finally:
        await cancel_and_wait(task)


def test_polar_day_and_night_conditions() -> None:

    rules = [
        rule("sun", "00:00", "00:00", {"kind": "app", "app": "weather"}, sun="day"),
    ]
    specs = automation(rules=rules)
    winter = plan(specs, location=Location("North", 80, 0))
    scheduler, _, _ = make(winter)
    assert scheduler.active == "clock"
    assert scheduler.status().next_change_at is not None  # check again as days lengthen
    scheduler.set_plan(plan(specs, location=Location("South", -80, 0)))
    assert scheduler.active == "weather"


async def test_weather_takeover_only_on_live_transitions() -> None:

    trigger = TRIGGER | {"source": "weather", "kind": "weather.rain", "ends_kind": "weather.dry"}
    scheduler, _, _ = make(plan(automation(triggers=[trigger])))
    weather = WeatherApp(WeatherConfig(notify_rain=True))
    tester = AppTester(weather, now=T0, preferences=Preferences(location=Location("Home", 50, 0)))

    def emit(event: AppEvent) -> None:
        scheduler.submit(event)

    await weather.start(replace(tester.context(), _emit_event=emit, app_id="weather"))
    forecast = SimulatedForecast(50, 0).sample(T0)

    async def report(code: int | None, *, simulated: bool = False, stale: bool = False) -> None:
        current = forecast.current.model_copy(update={"code": code})
        reading = forecast.model_copy(update={"current": current})
        at = T0 - timedelta(hours=2) if stale else T0
        tester.subscriptions["open-meteo"].set(snapshot(reading, at, simulated=simulated))
        await weather.update(UpdateContext(T0, lambda: None, tester.preferences))

    await report(0)
    await report(61, simulated=True)
    await report(61, stale=True)
    await report(None)
    assert scheduler.active == "clock"
    await report(61)
    assert scheduler.active == "weather"
    await report(0, stale=True)
    assert scheduler.active == "weather"
    await report(0)
    assert scheduler.active == "clock"
    await report(80)
    assert scheduler.dismiss()
    await report(63)
    assert scheduler.active == "clock"  # no repeats during the same rain spell
    await tester.stop()
