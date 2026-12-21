from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from pixelhub.providers import Replay
from tests.providers.fakes import T0, FakeClock

RACE = datetime(2026, 5, 24, 13, 0, tzinfo=UTC)


def lap(seconds: float, label: str) -> tuple[datetime, str]:
    return RACE + timedelta(seconds=seconds), label


SAMPLES = [lap(10, "b"), lap(0, "a"), lap(30, "c")]  # unordered on purpose


def test_position_and_latest_with_speed_and_delay() -> None:
    replay = Replay(SAMPLES, started_at=T0, speed=2.0, delay=timedelta(seconds=5))
    assert len(replay) == 3
    assert replay.origin == RACE
    assert replay.latest(T0) is None  # still inside the delay
    assert replay.position(T0 + timedelta(seconds=5)) == RACE
    assert replay.latest(T0 + timedelta(seconds=5)) == lap(0, "a")
    assert replay.latest(T0 + timedelta(seconds=9.9)) == lap(0, "a")
    assert replay.latest(T0 + timedelta(seconds=10)) == lap(10, "b")  # 10 s of race at 2x
    assert replay.wall_time(RACE + timedelta(seconds=30)) == T0 + timedelta(seconds=20)
    assert not replay.finished(T0 + timedelta(seconds=19))
    assert replay.finished(T0 + timedelta(seconds=20))


def test_explicit_origin_and_validation() -> None:
    replay = Replay(SAMPLES, started_at=T0, origin=RACE - timedelta(seconds=60))
    assert replay.latest(T0 + timedelta(seconds=59)) is None
    assert replay.latest(T0 + timedelta(seconds=60)) == lap(0, "a")
    with pytest.raises(ValueError, match="speed"):
        Replay(SAMPLES, started_at=T0, speed=0)
    with pytest.raises(ValueError, match="origin"):
        Replay([], started_at=T0)
    with pytest.raises(ValueError, match="timezone-aware"):
        Replay([(RACE.replace(tzinfo=None), "x")], started_at=T0)
    assert Replay([], started_at=T0, origin=RACE).finished(T0)


async def test_play_yields_each_sample_when_due(clock: FakeClock) -> None:
    replay = Replay(SAMPLES, started_at=T0, speed=2.0)
    seen: list[tuple[float, str]] = []

    async def consume() -> None:
        async for _, value in replay.play(clock):
            seen.append((clock.elapsed(), value))

    task = asyncio.create_task(consume())
    await clock.advance(0)
    assert seen == [(0, "a")]
    await clock.advance(4.9)
    assert seen == [(0, "a")]
    await clock.advance(0.1)
    assert seen == [(0, "a"), (5, "b")]
    await clock.advance(20)
    assert seen == [(0, "a"), (5, "b"), (15, "c")]
    assert task.done()


async def test_play_joins_mid_way_and_follows_delay_changes(clock: FakeClock) -> None:
    replay = Replay(SAMPLES, started_at=T0 - timedelta(seconds=12))
    seen: list[tuple[float, str]] = []

    async def consume() -> None:
        async for _, value in replay.play(clock):
            seen.append((clock.elapsed(), value))

    task = asyncio.create_task(consume())
    await clock.advance(0)
    assert seen == [(0, "b")]  # current sample first; "a" is history
    replay.delay = timedelta(seconds=10)  # e.g. sync to a delayed broadcast
    await clock.advance(18)  # "c" was due at 18 without the delay
    assert seen == [(0, "b")]
    await clock.advance(10)
    assert seen == [(0, "b"), (28, "c")]
    await task
