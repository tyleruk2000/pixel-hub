"""Weekly drafts are projected from the same local windows used at playback."""

from datetime import UTC, datetime

import pytest

from pixelhub.scheduler.model import AppTarget, AutomationSettings, PlaylistTarget
from pixelhub.scheduler.preview import preview
from pixelhub.scheduler.timetable import next_boundary
from pixelhub.sdk import Location
from tests.test_timetable import LONDON, NEW_YORK, make_rule


@pytest.mark.parametrize(
    ("month", "day", "minutes", "start"),
    [(3, 8, 1380, "03:30"), (11, 1, 1500, "02:30")],
)
def test_elapsed_day_and_dst_gap(month: int, day: int, minutes: int, start: str) -> None:
    when = datetime(2026, month, day, 8, tzinfo=UTC)
    settings = AutomationSettings(rules=(make_rule("02:30", "04:00", ("sun",)),))
    result = preview(settings, when, NEW_YORK, None, ("clock",), idle_app="clock", week=0)
    sunday = result.days[-1]
    assert sunday.minutes == minutes
    assert sum(b.duration for b in sunday.blocks) == minutes
    assert sunday.blocks[1].start == start
    assert sunday.blocks[1].end == "04:00"
    assert sunday.blocks[-1].end == "24:00"


def test_dated_solar_windows_and_no_location() -> None:
    when = datetime(2026, 3, 10, tzinfo=UTC)
    location = Location("London", 51.5, -0.12)
    settings = AutomationSettings(
        rules=(
            make_rule("00:00", "00:00", sun="day", end_date="2026-03-14"),
            make_rule("00:00", "00:00", rule_id="night", sun="night"),
        )
    )
    week = preview(settings, when, LONDON, location, ("clock",), idle_app="clock", week=0)
    assert [block.rule for block in week.days[0].blocks] == [1, 0, 1]
    assert week.days[0].blocks[1].start != week.days[5].blocks[1].start
    assert [block.rule for block in week.days[6].blocks] == [1, None, 1]
    dark = preview(settings, when, LONDON, None, ("clock",), idle_app="clock", week=0)
    assert all(day.blocks[0].source == "default" and len(day.blocks) == 1 for day in dark.days)


def test_sunday_wrap_overnight_disabled_rules_and_idle() -> None:
    settings = AutomationSettings(
        default=PlaylistTarget(playlist="default"),
        rules=(
            make_rule("00:00", "00:00", enabled=False),
            make_rule("10:00", "10:00", ("sun",), rule_id="weekend"),
        ),
    )
    when = datetime(2026, 11, 28, tzinfo=UTC)
    week = preview(settings, when, LONDON, None, ("clock", "testpattern"), idle_app="clock", week=0)
    assert [(block.rule, block.end) for block in week.days[0].blocks] == [
        (1, "10:00"),
        (None, "24:00"),
    ]
    assert [(block.rule, block.end) for block in week.days[6].blocks] == [
        (None, "10:00"),
        (1, "24:00"),
    ]
    assert week.idle
    assert week.fallback == AppTarget(app="clock")
    empty = preview(settings, when, LONDON, None, (), idle_app="clock", week=1)
    assert empty.days[0].date.isoformat() == "2026-11-30"
    assert empty.days[0].blocks[0].source == "idle"
    assert empty.fallback == AppTarget(app="clock")


def test_expired_solar_rule_has_no_future_boundary() -> None:
    rule = make_rule("00:00", "00:00", sun="day", end_date="2026-03-14")
    when = datetime(2026, 3, 20, tzinfo=UTC)
    assert next_boundary([rule], when, LONDON, Location("London", 51.5, -0.12)) is None
