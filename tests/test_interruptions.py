"""The interruption policy: matching, preemption, queueing, cooldown, debounce, caps."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from pixelhub.scheduler.interruptions import MAX_QUEUE, Context, Interruptions
from pixelhub.scheduler.model import EventTrigger
from pixelhub.sdk.events import AppEvent, priority_name
from tests.fakes import T0


def trigger(**fields: Any) -> EventTrigger:
    values: dict[str, Any] = {
        "id": "t",
        "name": "T",
        "min_priority": 0,
        "hold_s": 30,
        "cooldown_s": 0,
        "debounce_s": 0,
    }
    values.update(fields)
    return EventTrigger.model_validate(values)


def event(title: str, **fields: Any) -> AppEvent:
    values: dict[str, Any] = {"source": "flights", "kind": "overhead", "title": title}
    values.update(fields)
    return AppEvent.model_validate(values)


def ctx(seconds: float = 0, *, night: bool = False, held: bool = False) -> Context:
    return Context(
        now=T0 + timedelta(seconds=seconds),
        night=night,
        held=held,
        target=lambda _trigger, e: e.source,
    )


def titles(box: Interruptions) -> tuple[str | None, list[str]]:
    current = box.current.event.title if box.current else None
    return current, [i.event.title for i in box.queue]


def test_matching_uses_the_first_enabled_trigger() -> None:
    box = Interruptions()
    triggers = [
        trigger(id="off", enabled=False),
        trigger(id="kind", kind="race-start"),
        trigger(id="src", source="other"),
        trigger(id="loud", min_priority="high"),
        trigger(id="any"),
    ]
    assert box.submit(event("A"), triggers, ctx()).trigger == "any"
    assert box.submit(event("B", priority=80), triggers, ctx()).trigger == "loud"
    assert box.submit(event("C", kind="race-start"), triggers, ctx()).trigger == "kind"
    assert box.submit(event("D"), [trigger(min_priority="critical")], ctx()).outcome == "unmatched"


def test_higher_priority_preempts_and_the_other_resumes_with_what_is_left() -> None:
    box = Interruptions()
    triggers = [trigger()]
    assert box.submit(event("Plane"), triggers, ctx()).outcome == "shown"
    assert (
        box.submit(event("Fire", priority="high", hold_s=10), triggers, ctx(5)).outcome == "shown"
    )
    assert titles(box) == ("Fire", ["Plane"])
    assert box.advance(T0 + timedelta(seconds=15), held=False) is True
    assert titles(box) == ("Plane", [])
    assert box.current is not None
    assert box.current.until == T0 + timedelta(seconds=30)  # relevance kept counting


def test_equal_or_lower_priority_waits_in_priority_order() -> None:
    box = Interruptions()
    triggers = [trigger()]
    box.submit(event("First"), triggers, ctx())
    assert box.submit(event("Low", priority="low", hold_s=90), triggers, ctx(1)).outcome == "queued"
    assert box.submit(event("Same", hold_s=90), triggers, ctx(2)).outcome == "queued"
    assert titles(box) == ("First", ["Same", "Low"])
    box.advance(T0 + timedelta(seconds=30), held=False)
    assert titles(box) == ("Same", ["Low"])


def test_stale_queued_events_are_dropped() -> None:
    box = Interruptions()
    triggers = [trigger()]
    box.submit(event("Long", hold_s=60), triggers, ctx())
    box.submit(event("Short", hold_s=10), triggers, ctx())
    box.advance(T0 + timedelta(seconds=8), held=False)  # 2 s left: not worth showing
    assert titles(box) == ("Long", [])
    box.submit(event("Late", hold_s=5), triggers, ctx(57))
    box.advance(T0 + timedelta(seconds=60), held=False)
    assert titles(box) == (None, [])  # "Late" only had 2 s left


def test_queue_is_bounded() -> None:
    box = Interruptions()
    triggers = [trigger()]
    box.submit(event("Now", priority=90), triggers, ctx())
    for n in range(MAX_QUEUE):
        assert box.submit(event(f"Q{n}", priority=50 + n), triggers, ctx(n)).outcome == "queued"
    assert box.submit(event("Lowest", priority=10), triggers, ctx(9)).outcome == "dropped"
    assert box.submit(event("Higher", priority=80), triggers, ctx(10)).outcome == "queued"
    assert len(box.queue) == MAX_QUEUE
    assert "Q0" not in titles(box)[1]  # the lowest queued entry made room


def test_repeats_extend_up_to_the_cap_and_refresh_the_text() -> None:
    box = Interruptions()
    triggers = [trigger(hold_s=20, max_hold_s=45)]
    box.submit(event("Plane", dedupe_key="abc", detail="3000 FT"), triggers, ctx())
    result = box.submit(event("Plane", dedupe_key="abc", detail="2500 FT"), triggers, ctx(15))
    assert result.outcome == "extended"
    assert box.current is not None
    assert box.current.until == T0 + timedelta(seconds=35)
    assert box.current.event.detail == "2500 FT"
    box.submit(event("Plane", dedupe_key="abc"), triggers, ctx(30))
    assert box.current.until == T0 + timedelta(seconds=45)  # capped at max_hold_s


def test_debounce_drops_repeats_after_the_interruption_ends() -> None:
    box = Interruptions()
    triggers = [trigger(hold_s=10, debounce_s=30)]
    box.submit(event("Plane"), triggers, ctx())
    box.advance(T0 + timedelta(seconds=10), held=False)
    assert box.submit(event("Plane"), triggers, ctx(25)).outcome == "debounced"
    assert box.submit(event("Plane"), triggers, ctx(50)).outcome == "debounced"  # sliding window
    assert box.submit(event("Plane"), triggers, ctx(81)).outcome == "shown"


def test_cooldown_limits_how_often_a_trigger_fires() -> None:
    box = Interruptions()
    triggers = [trigger(hold_s=10, cooldown_s=60)]
    box.submit(event("A"), triggers, ctx())
    box.advance(T0 + timedelta(seconds=10), held=False)
    assert box.submit(event("B"), triggers, ctx(30)).outcome == "cooldown"
    assert box.submit(event("Fire", priority="critical"), triggers, ctx(31)).outcome == "shown"
    assert box.submit(event("C"), triggers, ctx(92)).outcome == "queued"  # behind the fire


def test_quiet_hours_and_held_displays() -> None:
    box = Interruptions()
    assert box.submit(event("A"), [trigger()], ctx(night=True)).outcome == "quiet"
    loud = [trigger(suppress_at_night=False)]
    assert box.submit(event("B"), loud, ctx(night=True, held=True)).outcome == "queued"
    assert box.advance(T0, held=True) is False  # still held by diagnostics
    assert box.advance(T0, held=False) is True
    assert titles(box) == ("B", [])


def test_clear_keeps_critical_interruptions() -> None:
    box = Interruptions()
    triggers = [trigger()]
    box.submit(event("Plane"), triggers, ctx())
    box.submit(event("Fire", priority="critical"), triggers, ctx())
    box.submit(event("Train"), triggers, ctx())
    box.clear()
    assert titles(box) == ("Fire", [])
    assert box.dismiss() is not None
    assert box.current is None


@pytest.mark.parametrize(
    ("value", "number", "name"),
    [("low", 10, "low"), ("normal", 50, "normal"), (75, 75, "high"), (95, 95, "critical")],
)
def test_priorities(value: str | int, number: int, name: str) -> None:
    parsed = event("X", priority=value)
    assert parsed.priority == number
    assert priority_name(parsed.priority) == name
    assert parsed.critical == (name == "critical")


def test_repeat_keys_are_local_to_their_source() -> None:
    box = Interruptions()
    triggers = [trigger()]
    a = event("Plane", dedupe_key="123")
    b = event("Train", dedupe_key="123", source="rail")
    box.submit(a, triggers, ctx())
    assert box.submit(b, triggers, ctx(1)).outcome == "queued"
    assert box.submit(b.model_copy(update={"clear": True}), triggers, ctx(2)).outcome == "cleared"
    assert titles(box) == ("Plane", [])
    assert box.submit(b, triggers, ctx(3)).outcome == "queued"


@pytest.mark.parametrize("held", [True, False])
def test_escalating_repeat_skips_the_countdown_and_diagnostics(held: bool) -> None:
    box = Interruptions()
    triggers = [trigger(announce_s=15)]
    alert = event("Outage")
    box.submit(alert, triggers, ctx(held=held))
    urgent = alert.model_copy(update={"priority": 100})
    box.submit(urgent, triggers, ctx(1, held=held))
    assert titles(box) == ("Outage", [])
    assert box.pending is None
    assert box.current
    assert box.current.event.critical
    assert box.current.until == T0 + timedelta(seconds=31)


def test_escalating_repeat_preempts_an_active_takeover() -> None:
    box = Interruptions()
    triggers = [trigger()]
    box.submit(event("First"), triggers, ctx())
    box.submit(event("Second"), triggers, ctx(1))
    box.submit(event("Second", priority="high"), triggers, ctx(2))
    assert titles(box) == ("Second", ["First"])
