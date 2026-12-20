"""Schedule periods: weekdays, overnight ranges, all-day rules and DST transitions."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from pixelhub.scheduler.localtime import at_local
from pixelhub.scheduler.model import ScheduleRule
from pixelhub.scheduler.timetable import matching_rule, next_boundary, rule_periods

LONDON = ZoneInfo("Europe/London")
NEW_YORK = ZoneInfo("America/New_York")


def at(text: str, tz: ZoneInfo = LONDON) -> datetime:
    """A local wall time in ``tz`` as an aware instant."""
    return datetime.fromisoformat(text).replace(tzinfo=tz)


def make_rule(
    start: str, end: str, days: tuple[str, ...] | None = None, **extra: Any
) -> ScheduleRule:
    fields: dict[str, Any] = {
        "id": extra.pop("rule_id", "r"),
        "name": "Rule",
        "start": start,
        "end": end,
        "target": {"kind": "app", "app": "clock"},
    }
    if days is not None:
        fields["days"] = days
    return ScheduleRule.model_validate(fields | extra)


def active(rule: ScheduleRule, instant: datetime, tz: ZoneInfo = LONDON) -> bool:
    return matching_rule([rule], instant, tz) is not None


def test_weekday_range() -> None:
    morning = make_rule("06:30", "08:30", ("mon", "tue", "wed", "thu", "fri"))
    assert active(morning, at("2026-11-30 06:30"))  # Monday, start is inclusive
    assert active(morning, at("2026-11-30 08:29:59"))
    assert not active(morning, at("2026-11-30 08:30"))  # end is exclusive
    assert not active(morning, at("2026-11-28 07:00"))  # Saturday
    assert not active(morning, at("2026-11-30 06:29"))


def test_overnight_range_belongs_to_the_day_it_starts() -> None:
    friday_night = make_rule("23:00", "06:30", ("fri",))
    assert active(friday_night, at("2026-11-27 23:30"))  # Friday
    assert active(friday_night, at("2026-11-28 03:00"))  # Saturday early: Friday's period
    assert not active(friday_night, at("2026-11-28 06:30"))
    assert not active(friday_night, at("2026-11-28 23:30"))  # Saturday night is not Friday
    assert not active(friday_night, at("2026-11-27 03:00"))  # Thursday's night


def test_equal_start_and_end_is_all_day() -> None:
    sunday = make_rule("00:00", "00:00", ("sun",))
    assert active(sunday, at("2026-11-29 00:00"))
    assert active(sunday, at("2026-11-29 23:59:59"))
    assert not active(sunday, at("2026-11-30 00:00"))


def test_first_enabled_match_wins() -> None:
    late = make_rule("22:00", "23:00", rule_id="late")
    wide = make_rule("20:00", "02:00", rule_id="wide")
    off = make_rule("20:00", "23:00", rule_id="off", enabled=False)
    found = matching_rule([off, late, wide], at("2026-11-28 22:30"), LONDON)
    assert found is not None
    assert found[0].id == "late"
    found = matching_rule([off, late, wide], at("2026-11-29 01:00"), LONDON)
    assert found is not None
    assert found[0].id == "wide"


def test_next_boundary_is_the_next_start_or_end_of_any_rule() -> None:
    rules = [make_rule("06:30", "08:30", ("mon",)), make_rule("23:00", "06:30")]
    now = at("2026-11-28 12:00")  # Saturday noon
    assert next_boundary(rules, now, LONDON) == at("2026-11-28 23:00")
    assert next_boundary(rules, at("2026-11-29 23:30"), LONDON) == at("2026-11-30 06:30")
    weekly = [make_rule("06:30", "08:30", ("mon",))]
    assert next_boundary(weekly, at("2026-11-30 09:00"), LONDON) == at("2026-12-07 06:30")
    assert next_boundary([], now, LONDON) is None


def test_overnight_rule_across_spring_forward() -> None:
    # Europe/London 2026-03-29: 01:00 GMT jumps to 02:00 BST.
    night = make_rule("23:00", "06:30", ("sat",))
    (period,) = [
        p
        for p in rule_periods(night, at("2026-03-29 03:00"), LONDON)
        if p.contains(at("2026-03-29 03:00"))
    ]
    assert period.start == datetime(2026, 3, 28, 23, 0, tzinfo=UTC)
    assert period.end == datetime(2026, 3, 29, 5, 30, tzinfo=UTC)  # 06:30 BST
    assert (period.end - period.start).total_seconds() == 6.5 * 3600


def test_overnight_rule_across_fall_back() -> None:
    # Europe/London 2026-10-25: 02:00 BST goes back to 01:00 GMT.
    night = make_rule("23:00", "06:30", ("sat",))
    instant = datetime(2026, 10, 25, 1, 30, tzinfo=UTC)  # 01:30 GMT, after the change
    (period,) = [p for p in rule_periods(night, instant, LONDON) if p.contains(instant)]
    assert period.start == datetime(2026, 10, 24, 22, 0, tzinfo=UTC)  # 23:00 BST
    assert period.end == datetime(2026, 10, 25, 6, 30, tzinfo=UTC)  # 06:30 GMT
    assert (period.end - period.start).total_seconds() == 8.5 * 3600


def test_wall_times_in_dst_gaps_and_overlaps() -> None:
    # America/New_York 2026-03-08: 02:00 EST jumps to 03:00 EDT; 2026-11-01: 02:00 EDT -> 01:00 EST.
    skipped = at_local(date(2026, 3, 8), 2 * 60 + 30, NEW_YORK)
    assert skipped.astimezone(NEW_YORK).strftime("%H:%M") == "03:30"  # shifted by the gap
    repeated = at_local(date(2026, 11, 1), 1 * 60 + 30, NEW_YORK)
    assert repeated == datetime(2026, 11, 1, 5, 30, tzinfo=UTC)  # first 01:30 (EDT)
    rule = make_rule("02:15", "02:45", ("sun",))
    found = matching_rule([rule], datetime(2026, 3, 8, 7, 30, tzinfo=UTC), NEW_YORK)  # 03:30 EDT
    assert found is not None
    assert found[1].start == datetime(2026, 3, 8, 7, 15, tzinfo=UTC)


def test_rules_follow_the_time_zone() -> None:
    rule = make_rule("09:00", "10:00")
    instant = datetime(2026, 11, 28, 14, 30, tzinfo=UTC)
    assert active(rule, instant, NEW_YORK)  # 09:30 EST
    assert not active(rule, instant, LONDON)


@pytest.mark.parametrize(
    "fields",
    [
        {"start": "24:00"},
        {"start": "7:00"},
        {"days": []},
        {"days": ["mon", "mon"]},
        {"days": ["moon"]},
        {"target": {"kind": "playlist"}},
        {"name": ""},
    ],
)
def test_rule_validation(fields: dict[str, Any]) -> None:
    base: dict[str, Any] = {"id": "r", "name": "R", "start": "07:00", "end": "08:00"}
    base["target"] = {"kind": "app", "app": "clock"}
    with pytest.raises(ValidationError):
        ScheduleRule.model_validate(base | fields)


def test_dates_limit_local_start_day_even_beyond_lookahead() -> None:
    rule = make_rule("23:00", "04:00", ("fri",), start_date="2027-01-01", end_date="2027-01-01")
    now = at("2026-11-28 10:00", NEW_YORK)
    assert next_boundary([rule], now, NEW_YORK) == at("2027-01-01 23:00", NEW_YORK)
    assert not active(rule, at("2026-12-25 23:00", NEW_YORK), NEW_YORK)
    assert active(rule, at("2027-01-02 03:59", NEW_YORK), NEW_YORK)
    assert next_boundary([rule], at("2027-01-02 04:00", NEW_YORK), NEW_YORK) is None
    with pytest.raises(ValidationError):
        make_rule("10:00", "12:00", start_date="2027-02-02", end_date="2027-02-01")
