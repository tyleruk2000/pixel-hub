from __future__ import annotations

import zoneinfo
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import ValidationError

from pixelhub.apps import countdown
from pixelhub.apps.countdown import CountdownApp, CountdownConfig, read, split, targets
from pixelhub.render import Canvas
from pixelhub.sdk import AppContext, AppEvent, Preferences, RenderContext, UpdateContext
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

LONDON = zoneinfo.ZoneInfo("Europe/London")
PREFS = Preferences(timezone=LONDON)
NOW = datetime(2026, 11, 28, 21, 47, 38, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _forget_reached() -> Iterator[None]:
    countdown._REACHED.clear()
    yield
    countdown._REACHED.clear()


def config(**values: Any) -> CountdownConfig:
    return CountdownConfig.model_validate(values)


def render(app: CountdownApp, width: int, height: int, now: datetime = NOW) -> Canvas:
    canvas = Canvas(width, height)
    app.render(canvas, RenderContext(now, width, height, 100, lambda: None, PREFS))
    return canvas


def test_parses_friendly_local_times() -> None:
    cfg = config(at_1="2026-12-25", at_2="2026-12-25 18:30", at_3="2026-12-25T18:30:15")
    assert [t.at.isoformat() for t in targets(cfg, LONDON)] == [
        "2026-12-25T00:00:00+00:00",
        "2026-12-25T18:30:00+00:00",
        "2026-12-25T18:30:15+00:00",
    ]
    assert cfg.model_dump()["at_2"] == "2026-12-25 18:30"
    assert config(at_1="").at_1 is None


@pytest.mark.parametrize("bad", ["next friday", "2026-12-25T10:00+01:00", "2026-13-01"])
def test_rejects_unclear_times(bad: str) -> None:
    with pytest.raises(ValidationError):
        config(at_1=bad)


def test_counts_real_time_across_a_dst_change() -> None:
    (target,) = targets(config(at_1="2026-03-29 12:00"), LONDON)  # BST from 01:00 UTC
    reading = read(target, datetime(2026, 3, 28, 12, 0, tzinfo=UTC))
    assert split(reading.seconds) == (0, 23, 0, 0)  # the calendar says a day; it is 23 h
    assert reading.days == 1


def test_a_time_in_the_skipped_hour_uses_the_offset_before_the_change() -> None:
    (target,) = targets(config(at_1="2026-03-29 01:30"), LONDON)
    assert target.at.astimezone(UTC) == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)


def test_phases_before_today_after() -> None:
    (target,) = targets(config(at_1="2026-11-28 14:00"), LONDON)
    assert read(target, datetime(2026, 11, 28, 13, 59, 59, tzinfo=UTC)).phase == "before"
    assert read(target, datetime(2026, 11, 28, 14, 0, tzinfo=UTC)).phase == "today"
    assert read(target, datetime(2026, 11, 28, 23, 59, tzinfo=UTC)).phase == "today"
    after = read(target, datetime(2026, 11, 29, 0, 0, 1, tzinfo=UTC))
    assert (after.phase, after.days, after.seconds) == ("after", -1, 10 * 3600 + 1)


def test_partial_seconds_round_up_before_the_moment() -> None:
    (target,) = targets(config(at_1="2026-11-28 14:00"), LONDON)
    assert read(target, datetime(2026, 11, 28, 13, 59, 59, 500000, tzinfo=UTC)).seconds == 1


def test_hidden_past_targets_leave_a_notice() -> None:
    app = CountdownApp(config(at_1="2026-01-01", after="hide"))
    canvas = render(app, 128, 64)
    assert canvas.image.getbbox() is not None  # never blank


class Recorder:
    def __init__(self) -> None:
        self.events: list[AppEvent] = []

    async def run(self, app: CountdownApp, *times: datetime) -> None:
        await app.start(
            AppContext(
                times[0], PREFS, lambda: None, _emit_event=self.events.append, app_id="countdown"
            )
        )
        for now in times:
            await app.update(UpdateContext(now, lambda: None, PREFS))


async def test_reached_event_once_even_across_saves() -> None:
    rec = Recorder()
    cfg = config(event_1="Race day", at_1="2026-11-29 14:00")
    moment = datetime(2026, 11, 29, 14, 0, tzinfo=UTC)
    await rec.run(
        CountdownApp(cfg), moment - timedelta(seconds=1), moment, moment + timedelta(seconds=1)
    )
    await rec.run(
        CountdownApp(cfg.model_copy(update={"color": (255, 0, 0)})), moment + timedelta(minutes=1)
    )
    assert [(e.kind, e.title, e.dedupe_key) for e in rec.events] == [
        ("countdown.reached", "RACE DAY NOW", "countdown:RACE DAY@2026-11-29T14:00")
    ]


async def test_no_event_for_targets_long_past_at_start() -> None:
    rec = Recorder()
    await rec.run(CountdownApp(config(at_1="2026-11-28 09:00")), NOW)
    assert rec.events == []


async def test_state_lists_targets() -> None:
    app = CountdownApp(config(at_1="2026-12-25", event_2="race", at_2="2026-01-01"))
    await Recorder().run(app, NOW)
    state = app.state()["targets"]
    assert [(t["label"], t["phase"]) for t in state] == [("HOLIDAY", "before"), ("RACE", "after")]


@pytest.mark.parametrize(
    ("name", "values", "now"),
    [
        ("full", {"at_1": "2026-12-25"}, NOW),
        ("hours", {"event_1": "RACE DAY", "at_1": "2026-11-29 14:00", "color": "amber"}, NOW),
        ("days", {"event_1": "NEW YEAR", "at_1": "2027-01-01", "display": "days"}, NOW),
        ("today", {"event_1": "RACE DAY", "at_1": "2026-11-28 14:00"}, NOW),
        ("after", {"event_1": "LAUNCH", "at_1": "2026-10-01 09:30"}, NOW),
        (
            "second_of_two",
            {"at_1": "2026-12-25", "event_2": "RACE", "at_2": "2027-03-07 05:00"},
            NOW + timedelta(seconds=10),
        ),
        ("none_left", {"at_1": "2026-01-01", "after": "hide"}, NOW),
    ],
)
@pytest.mark.parametrize("size", [(128, 64), (64, 32)])
def test_countdown_golden(
    tmp_path: Path, name: str, values: dict[str, Any], now: datetime, size: tuple[int, int]
) -> None:
    width, height = size
    app = CountdownApp(config(**values))
    assert_golden(
        render(app, width, height, now).image, f"countdown_{name}_{width}x{height}", tmp_path
    )
