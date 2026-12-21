"""Push providers in the ProviderManager: listen while subscribed, backoff, freshness."""

from __future__ import annotations

import asyncio
from collections.abc import Hashable
from datetime import datetime, timedelta

from pixelhub.providers import ProviderManager, ProviderState, PushProvider, PushSink, Snapshot
from tests.providers.fakes import T0, FakeClock, settle


class Feed:
    """A fake push source the tests drive."""

    def __init__(self) -> None:
        self.sinks: list[PushSink[int]] = []
        self.listens = 0
        self.fail: asyncio.Event = asyncio.Event()

    def send(self, value: int, at: datetime | None = None) -> None:
        for sink in list(self.sinks):
            sink.value(value, at)


class Simulated:
    def sample(self, now: datetime) -> int:
        return now.minute


class Counter(PushProvider[int]):
    id = "counter"
    refresh_interval = timedelta(seconds=10)
    stale_after = timedelta(seconds=60)

    def __init__(self, feed: Feed, name: str = "a") -> None:
        self.feed = feed
        self.name = name

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.name,)

    async def listen(self, sink: PushSink[int]) -> None:
        self.feed.listens += 1
        self.feed.sinks.append(sink)
        try:
            await self.feed.fail.wait()
            raise ConnectionError("link lost")
        finally:
            self.feed.sinks.remove(sink)

    def simulated(self) -> Simulated:
        return Simulated()


async def test_values_arrive_without_polling_and_share_one_listener(
    manager: ProviderManager, clock: FakeClock
) -> None:
    feed = Feed()
    seen: list[Snapshot[int]] = []
    a = manager.subscribe(Counter(feed), on_change=seen.append)
    b = manager.subscribe(Counter(feed))
    await settle()
    assert feed.listens == 1
    assert a.status().state is ProviderState.PENDING
    feed.send(5)
    assert a.snapshot is not None
    assert a.snapshot.value == 5
    assert b.snapshot is a.snapshot
    feed.send(5)  # same value: no change notification
    feed.send(6, T0 - timedelta(seconds=3))
    assert [s.value for s in seen] == [5, 6]
    assert a.snapshot.fetched_at == T0 - timedelta(seconds=3)  # receive time, not "now"
    await clock.advance(120)
    assert a.status().state is ProviderState.STALE  # never refreshed by itself
    a.close()
    b.close()
    await settle()
    assert feed.sinks == []  # the last unsubscribe stops listening


async def test_lost_link_keeps_last_value_and_retries_with_backoff(
    manager: ProviderManager, clock: FakeClock
) -> None:
    feed = Feed()
    sub = manager.subscribe(Counter(feed))
    await settle()
    feed.send(1)
    feed.fail.set()
    await settle()
    status = sub.status()
    assert status.state is ProviderState.ERROR
    assert status.last_error == "ConnectionError: link lost"
    assert sub.snapshot is not None
    assert sub.snapshot.value == 1
    feed.fail = asyncio.Event()
    await clock.advance(1.9)
    assert feed.listens == 1
    await clock.advance(0.1)  # backoff_base 2 s, no jitter in these tests
    assert feed.listens == 2
    feed.sinks[0].ok()
    assert sub.status().state is ProviderState.OK
    sub.close()


async def test_stale_sink_is_inert_after_listen_ends(
    manager: ProviderManager, clock: FakeClock
) -> None:
    feed = Feed()
    sub = manager.subscribe(Counter(feed))
    await settle()
    old = feed.sinks[0]
    feed.fail.set()
    await settle()
    old.value(99)
    assert sub.snapshot is None
    sub.close()
    del clock


async def test_simulation_samples_on_the_refresh_interval(clock: FakeClock) -> None:
    manager = ProviderManager(clock=clock, simulate=True, rng=lambda: 1.0)
    manager.start()
    feed = Feed()
    sub = manager.subscribe(Counter(feed))
    await settle()
    assert feed.listens == 0
    assert sub.snapshot is not None
    assert sub.snapshot.simulated
    await manager.aclose()


async def test_fail_reports_an_error_without_ending_the_listen(
    manager: ProviderManager, clock: FakeClock
) -> None:
    feed = Feed()
    sub = manager.subscribe(Counter(feed))
    await settle()
    feed.send(3)
    feed.sinks[0].fail("broker unreachable")
    status = sub.status()
    assert status.state is ProviderState.ERROR
    assert status.last_error == "broker unreachable"
    assert sub.snapshot is not None
    assert sub.snapshot.value == 3
    feed.sinks[0].ok()
    assert sub.status().state is ProviderState.OK
    assert feed.listens == 1
    sub.close()
    del clock
