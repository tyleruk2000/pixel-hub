"""Calm takeovers: announce (Stay / Go now), the minimum gap between takeovers, "only while
it lasts" (clear and ends_kind), and trigger days and hours. All under the fake clock."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import ValidationError

from pixelhub.apps.alert import Announcement, draw_announcement
from pixelhub.engine.tasks import cancel_and_wait
from pixelhub.render import Canvas
from pixelhub.scheduler import AutomationSettings
from pixelhub.scheduler.interruptions import Context, Interruptions
from pixelhub.scheduler.model import EventTrigger
from pixelhub.sdk import RenderContext, RenderProfile
from pixelhub.sdk.events import AppEvent
from tests.apiclient import hub_of
from tests.apiclient import running as running_app
from tests.fakes import T0, FakeClock
from tests.golden import assert_golden
from tests.test_scheduler import event, make, plan, running

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pixelhub.config import BootConfig


def trigger(**fields: Any) -> EventTrigger:
    values: dict[str, Any] = {
        "id": "t",
        "name": "T",
        "min_priority": 0,
        "hold_s": 30,
        "cooldown_s": 0,
        "debounce_s": 0,
    }
    return EventTrigger.model_validate(values | fields)


def ev(title: str, **fields: Any) -> AppEvent:
    values: dict[str, Any] = {"source": "flights", "kind": "overhead", "title": title}
    return AppEvent.model_validate(values | fields)


def at(seconds: float = 0, *, gap: float = 0, held: bool = False) -> Context:
    return Context(
        now=T0 + timedelta(seconds=seconds),
        night=False,
        held=held,
        target=lambda _t, e: e.source,
        min_gap_s=gap,
    )


def later(seconds: float) -> Any:
    return T0 + timedelta(seconds=seconds)


# -- announce ----------------------------------------------------------------------------


def test_announce_then_show_with_full_hold() -> None:
    box = Interruptions()
    triggers = [trigger(announce_s=5)]
    result = box.submit(ev("Plane"), triggers, at())
    assert result.outcome == "announced"
    assert box.current is None
    assert box.pending is not None
    assert box.pending.starts_at == later(5)
    assert box.next_deadline() == later(5)
    box.advance(later(4), held=False)
    assert box.current is None
    box.advance(later(5), held=False)
    assert box.current is not None
    assert box.pending is None
    assert box.current.until == later(35)  # the hold counts from the switch


def test_critical_events_never_wait() -> None:
    box = Interruptions()
    result = box.submit(ev("Fire", priority="critical"), [trigger(announce_s=5)], at())
    assert result.outcome == "shown"


def test_stay_cancels_and_ignores_repeats_until_it_would_have_ended() -> None:
    box = Interruptions()
    triggers = [trigger(announce_s=5, max_hold_s=30)]
    box.submit(ev("Plane"), triggers, at())
    stayed = box.stay()
    assert stayed is not None
    assert box.pending is None
    assert box.current is None
    assert box.submit(ev("Plane"), triggers, at(10)).outcome == "stayed"
    box.advance(later(36), held=False)
    assert box.submit(ev("Plane"), triggers, at(36)).outcome == "announced"
    assert box.stay() is not None
    assert box.stay() is None  # nothing announced any more


def test_go_now_shows_at_once() -> None:
    box = Interruptions()
    box.submit(ev("Plane"), [trigger(announce_s=10)], at())
    started = box.go()
    assert started is not None
    assert box.current is not None
    assert box.current.starts_at is None
    assert box.go() is None


def test_repeats_while_announced_extend_it() -> None:
    box = Interruptions()
    triggers = [trigger(announce_s=5, hold_s=10, max_hold_s=60)]
    box.submit(ev("Plane"), triggers, at())
    assert box.submit(ev("Plane"), triggers, at(3)).outcome == "extended"
    assert box.pending is not None
    assert box.pending.until == later(18)


def test_a_higher_priority_replaces_the_announcement_which_waits() -> None:
    box = Interruptions()
    triggers = [trigger(announce_s=5)]
    box.submit(ev("Plane"), triggers, at())
    assert box.submit(ev("Storm", priority="high"), triggers, at(1)).outcome == "announced"
    assert box.pending is not None
    assert box.pending.event.title == "Storm"
    assert [i.event.title for i in box.queue] == ["Plane"]
    assert box.queue[0].starts_at is None
    assert box.submit(ev("Bird", priority="low"), triggers, at(2)).outcome == "queued"


def test_diagnostics_put_the_announcement_back_in_the_queue() -> None:
    box = Interruptions()
    box.submit(ev("Plane"), [trigger(announce_s=5)], at())
    box.advance(later(1), held=True)
    assert box.pending is None
    assert len(box.queue) == 1
    box.advance(later(2), held=False)
    assert box.pending is not None
    assert box.pending.starts_at == later(7)


# -- minimum gap -------------------------------------------------------------------------


def test_minimum_gap_between_takeovers() -> None:
    box = Interruptions()
    triggers = [trigger(hold_s=10)]
    assert box.submit(ev("One"), triggers, at(gap=60)).outcome == "shown"
    box.advance(later(10), held=False, min_gap_s=60)
    assert box.current is None
    assert box.last_end == later(10)
    assert box.submit(ev("Two"), triggers, at(20, gap=60)).outcome == "queued"
    assert box.next_deadline(60) == later(70)
    box.advance(later(69), held=False, min_gap_s=60)
    assert box.current is None
    box.advance(later(70), held=False, min_gap_s=60)
    assert box.current is None  # "Two" was only relevant until 50 s
    assert box.submit(ev("Fire", priority="critical"), triggers, at(71, gap=60)).outcome == "shown"


def test_gap_lets_a_long_event_through_when_it_ends() -> None:
    box = Interruptions()
    triggers = [trigger(hold_s=10, max_hold_s=300)]
    box.submit(ev("One"), triggers, at(gap=30))
    box.advance(later(10), held=False, min_gap_s=30)
    box.submit(ev("Two", hold_s=120), triggers, at(15, gap=30))
    box.advance(later(40), held=False, min_gap_s=30)
    assert box.current is not None
    assert box.current.event.title == "Two"


# -- only while it lasts -----------------------------------------------------------------


def test_until_clear_holds_until_the_source_clears_it() -> None:
    box = Interruptions()
    triggers = [trigger(until_clear=True, hold_s=10, max_hold_s=600)]
    box.submit(ev("Plane", dedupe_key="ac:1"), triggers, at())
    assert box.current is not None
    assert box.current.until == later(600)
    cleared = box.submit(ev("Plane", dedupe_key="ac:1", clear=True), triggers, at(42))
    assert cleared.outcome == "cleared"
    assert box.current is None
    assert box.last_end == later(42)
    assert box.submit(ev("Other", clear=True), triggers, at(43)).outcome == "unmatched"


def test_ends_kind_from_the_same_source_ends_it() -> None:
    box = Interruptions()
    triggers = [trigger(kind="overhead", ends_kind="gone", until_clear=True, max_hold_s=600)]
    box.submit(ev("Plane"), triggers, at())
    assert box.submit(ev("Bye", kind="gone", source="elsewhere"), triggers, at(5)).outcome == (
        "unmatched"
    )
    assert box.submit(ev("Bye", kind="gone"), triggers, at(6)).outcome == "cleared"
    assert box.current is None


def test_clear_also_drops_announced_and_queued() -> None:
    box = Interruptions()
    triggers = [trigger(announce_s=5)]
    box.submit(ev("A", dedupe_key="a"), triggers, at())
    assert box.submit(ev("A", dedupe_key="a", clear=True), triggers, at(1)).outcome == "cleared"
    assert box.pending is None


# -- days and hours ----------------------------------------------------------------------


def test_trigger_window_needs_both_ends_and_distinct_days() -> None:
    with pytest.raises(ValidationError):
        trigger(active_from="08:00")
    with pytest.raises(ValidationError):
        trigger(days=["mon", "mon"])
    assert trigger(days=["sat"]).windowed
    assert not trigger().windowed


def test_scheduler_honours_trigger_days_and_hours() -> None:
    # T0 is Saturday 12:00 in London.
    settings = AutomationSettings.model_validate(
        {
            "triggers": [
                {"id": "weekdays", "name": "W", "days": ["mon", "tue"], "cooldown_s": 0},
                {
                    "id": "lunch",
                    "name": "L",
                    "active_from": "11:30",
                    "active_until": "12:30",
                    "cooldown_s": 0,
                },
            ]
        }
    )
    scheduler, _clock, _ = make(plan(settings))
    assert scheduler.submit(event()).trigger == "lunch"
    night = settings.model_copy(
        update={
            "triggers": (
                EventTrigger(
                    id="night", name="N", active_from="22:00", active_until="06:00", cooldown_s=0
                ),
            )
        }
    )
    scheduler.set_plan(plan(night))
    assert scheduler.submit(event("Other")).outcome == "unmatched"


# -- the scheduler with a clock ----------------------------------------------------------


async def test_scheduler_announces_stays_and_goes() -> None:
    settings = AutomationSettings.model_validate(
        {
            "triggers": [
                {
                    "id": "t",
                    "name": "W",
                    "hold_s": 20,
                    "cooldown_s": 0,
                    "debounce_s": 0,
                    "announce_s": 3,
                }
            ],
            "takeovers": {"min_gap_s": 30},
        }
    )
    ticks: list[int] = []
    scheduler, clock, recorder = make(plan(settings))
    scheduler._on_announce = lambda: ticks.append(1)
    task = await running(scheduler)
    assert scheduler.submit(event()).outcome == "announced"
    status = scheduler.status()
    assert (status.active, status.mode) == ("clock", "default")
    assert status.pending is not None
    assert (status.next_change_at, status.next_app) == (T0 + timedelta(seconds=3), "weather")
    await clock.advance(1)
    await clock.advance(1)
    assert len(ticks) >= 2  # the countdown re-renders once a second
    await clock.advance(1)
    assert scheduler.active == "weather"
    await clock.advance(20)
    assert scheduler.active == "clock"
    # Within the minimum gap the next one waits; after it, it is announced again.
    assert scheduler.submit(event("Second", hold_s=60)).outcome == "queued"
    await clock.advance(30)
    assert scheduler.status().pending is not None
    assert scheduler.stay() is not None
    assert scheduler.active == "clock"
    assert scheduler.go_now() is None
    assert scheduler.submit(event("Third")).outcome == "announced"  # the gap has passed
    await cancel_and_wait(task)
    assert recorder.switches[0] == ("weather", "Event: Aircraft overhead")


# -- the on-screen announcement ----------------------------------------------------------


@pytest.mark.parametrize(
    ("size", "profile"),
    [
        ((128, 64), RenderProfile.MATRIX),
        ((64, 32), RenderProfile.MATRIX),
        ((800, 480), RenderProfile.COLOUR),
    ],
)
def test_announcement_golden(size: tuple[int, int], profile: RenderProfile, tmp_path: Path) -> None:
    width, height = size
    canvas = Canvas(width, height)
    canvas.fill((0, 0, 0))
    canvas.rect(0, 0, width, height - 1, (40, 40, 40))
    ctx = RenderContext(T0, width, height, 100, lambda: None, profile=profile)
    draw_announcement(canvas, ctx, Announcement("Aircraft", 3, "high"))
    assert_golden(canvas.image, f"takeover_announce_{width}x{height}_{profile}", tmp_path)


def test_paper_gets_no_countdown() -> None:
    canvas = Canvas(400, 300)
    canvas.fill((255, 255, 255))
    before = canvas.to_bytes()
    ctx = RenderContext(T0, 400, 300, 100, lambda: None, profile=RenderProfile.EINK)
    draw_announcement(canvas, ctx, Announcement("Aircraft", 3, "normal"))
    assert canvas.to_bytes() == before


# -- through the API and display input ---------------------------------------------------


def test_api_and_input_stay_and_go(make_boot: Callable[..., BootConfig]) -> None:
    with running_app(make_boot(), clock=FakeClock()) as client:
        settings = client.get("/api/automation").json()["settings"]
        trigger = {
            "id": "t",
            "name": "Alerts",
            "action": {"kind": "alert"},
            "announce_s": 5,
            "cooldown_s": 0,
        }
        assert client.put("/api/automation", json=settings | {"triggers": [trigger]}).is_success
        assert client.post("/api/events/pending/stay", json={}).status_code == 404
        body = client.post("/api/events", json={"kind": "x", "title": "One"}).json()
        assert body["outcome"] == "announced"
        assert body["status"]["pending"]["starts_at"] == body["status"]["next_change_at"]
        assert client.get("/api/display").json()["active_app"] == "clock"
        hub = hub_of(client)
        announcement = hub.announcement()
        assert announcement == Announcement("One", 5, "normal")
        assert hub.takeover_input("refresh") is None
        assert hub.takeover_input("select") == "stay"
        assert client.get("/api/automation").json()["status"]["pending"] is None
        client.post("/api/events", json={"kind": "x", "title": "Two"})
        assert hub.takeover_input("next") == "go"
        assert client.get("/api/display").json()["active_app"] == "alert"
        # A higher priority over a takeover switches at once: nothing is announced.
        three = {"kind": "x", "title": "Three", "priority": "high"}
        assert client.post("/api/events", json=three).json()["outcome"] == "shown"
        assert client.post("/api/events/pending/go", json={}).status_code == 404
