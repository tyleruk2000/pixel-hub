from __future__ import annotations

import asyncio
import email.utils
import logging
from datetime import timedelta

import httpx
import pytest

from pixelhub import __version__
from pixelhub.providers import (
    SIMULATED,
    ProviderClosedError,
    ProviderKey,
    ProviderManager,
    ProviderState,
    Snapshot,
    backoff_delay,
    describe_error,
    parse_retry_after,
)
from tests.providers.fakes import (
    T0,
    ExampleWeather,
    FakeAPI,
    FakeClock,
    Reading,
    SimulatedWeather,
    hang,
    reading,
    settle,
)

LONDON = (51.5, -0.12)


class FlakyWeather(ExampleWeather):
    id = "flaky-weather"
    backoff_base = timedelta(seconds=5)
    backoff_max = timedelta(seconds=40)


class LimitedWeather(ExampleWeather):
    id = "limited-weather"
    min_request_interval = timedelta(seconds=30)


async def test_two_subscribers_share_one_fetch_and_cache_entry(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI
) -> None:
    seen_a: list[Snapshot[Reading]] = []
    seen_b: list[Snapshot[Reading]] = []
    # Different raw coordinates, same rounded params: one key.
    a = manager.subscribe(ExampleWeather(51.501, -0.1201), on_change=seen_a.append)
    b = manager.subscribe(ExampleWeather(51.499, -0.1199), on_change=seen_b.append)
    assert a.key == b.key == ProviderKey("example-weather", LONDON)

    await clock.advance(0)
    assert api.times == [0]
    assert a.snapshot is b.snapshot
    assert a.snapshot is not None
    assert a.snapshot.value == Reading(temperature_c=20.0, condition="sunny")
    assert a.snapshot.fetched_at == T0
    assert a.snapshot.source == "weather.example.test"
    assert not a.snapshot.simulated
    assert len(seen_a) == len(seen_b) == 1

    await clock.advance(600)
    assert api.times == [0, 600]
    assert len(seen_a) == 1  # same value again: no change notification
    assert a.snapshot.fetched_at == T0 + timedelta(seconds=600)

    api.responder = lambda _r: reading(21.5)
    await clock.advance(600)
    assert [s.value.temperature_c for s in seen_a] == [20.0, 21.5]
    assert seen_b == seen_a
    assert len(manager.statuses()) == 1


async def test_distinct_params_get_distinct_entries(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI
) -> None:
    manager.subscribe(ExampleWeather(*LONDON))
    manager.subscribe(ExampleWeather(48.85, 2.35))
    await clock.advance(0)
    assert len(api.requests) == 2
    assert {s.key for s in manager.statuses()} == {
        "example-weather(51.5, -0.12)",
        "example-weather(48.85, 2.35)",
    }


async def test_polls_only_while_subscribed(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI
) -> None:
    first = manager.subscribe(ExampleWeather(*LONDON))
    second = manager.subscribe(ExampleWeather(*LONDON))
    await clock.advance(0)
    first.close()
    first.close()  # idempotent
    await clock.advance(600)
    assert api.times == [0, 600]
    assert second.status().subscribers == 1

    second.close()
    status = manager.status(second.key)
    assert status is not None
    assert status.state is ProviderState.IDLE
    assert status.next_attempt is None
    await clock.advance(7200)
    assert api.times == [0, 600]  # nothing while idle
    # The cached snapshot outlives the subscription.
    assert manager.snapshot(second.key) is not None

    # Data is now stale and overdue: a new subscriber triggers an immediate fetch.
    manager.subscribe(ExampleWeather(*LONDON))
    await clock.advance(0)
    assert api.times == [0, 600, 7800]


async def test_resubscribing_with_fresh_data_waits_for_refresh(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI
) -> None:
    with manager.subscribe(ExampleWeather(*LONDON)):
        await clock.advance(60)
    sub = manager.subscribe(ExampleWeather(*LONDON))
    assert sub.snapshot is not None  # served from cache straight away
    await clock.advance(500)
    assert api.times == [0]
    await clock.advance(40)
    assert api.times == [0, 600]


async def test_subscribe_before_start_polls_once_started(clock: FakeClock, api: FakeAPI) -> None:
    providers = ProviderManager(clock=clock, transport=api.transport())
    sub = providers.subscribe(ExampleWeather(*LONDON))
    await clock.advance(10)
    assert api.requests == []
    assert sub.status().state is ProviderState.PENDING
    async with providers:
        await clock.advance(0)
        assert api.times == [10]
        assert sub.status().state is ProviderState.OK


async def test_backoff_doubles_up_to_cap_then_resets_on_success(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI
) -> None:
    api.responder = lambda _r: httpx.Response(500)
    sub = manager.subscribe(FlakyWeather(*LONDON))
    await clock.advance(120)
    # 5, 10, 20, 40, then capped at 40.
    assert api.times == [0, 5, 15, 35, 75, 115]
    status = sub.status()
    assert status.state is ProviderState.ERROR
    assert status.consecutive_failures == 6
    assert status.last_error == "HTTP 500 Internal Server Error"
    assert status.next_attempt == T0 + timedelta(seconds=155)
    assert sub.snapshot is None  # missing data stays missing

    api.responder = lambda _r: reading()
    await clock.advance(40)
    status = sub.status()
    assert status.state is ProviderState.OK
    assert status.consecutive_failures == 0
    assert status.last_error is None
    assert status.last_success == T0 + timedelta(seconds=155)
    assert status.next_attempt == T0 + timedelta(seconds=155 + 600)

    # A later failure starts again from the base delay.
    api.responder = lambda _r: httpx.Response(502)
    await clock.advance(600)
    await clock.advance(5)
    assert api.times[-2:] == [755, 760]


def test_backoff_delay_jitter_bounds() -> None:
    base, cap = timedelta(seconds=5), timedelta(seconds=60)
    assert backoff_delay(1, base, cap, 0.0) == timedelta(seconds=2.5)
    assert backoff_delay(1, base, cap, 1.0) == timedelta(seconds=5)
    assert backoff_delay(3, base, cap, 0.5) == timedelta(seconds=15)
    assert backoff_delay(10, base, cap, 0.0) == timedelta(seconds=30)
    assert backoff_delay(10_000, base, cap, 1.0) == cap


async def test_jitter_comes_from_injected_rng(clock: FakeClock, api: FakeAPI) -> None:
    api.responder = lambda _r: httpx.Response(500)
    async with ProviderManager(clock=clock, transport=api.transport(), rng=lambda: 0.0) as m:
        m.subscribe(FlakyWeather(*LONDON))
        await clock.advance(20)
    assert api.times == [0, 2.5, 7.5, 17.5]


@pytest.mark.parametrize(
    "case",
    [
        (429, "120", 120),
        (503, email.utils.format_datetime(T0 + timedelta(seconds=300), usegmt=True), 300),
        (429, "1", 5),  # shorter than the backoff: backoff wins
        (429, "999999", 3600),  # clamped to RETRY_AFTER_MAX
        (500, "120", 5),  # only honoured on 429/503
    ],
)
async def test_retry_after_is_honoured(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI, case: tuple[int, str, int]
) -> None:
    status, retry_after, expected_next = case
    api.responder = lambda _r: httpx.Response(status, headers={"Retry-After": retry_after})
    sub = manager.subscribe(FlakyWeather(*LONDON))
    await clock.advance(0)
    assert sub.status().next_attempt == T0 + timedelta(seconds=expected_next)
    await clock.advance(expected_next)
    assert api.times == [0, expected_next]


def test_parse_retry_after() -> None:
    assert parse_retry_after(" 30 ", T0) == timedelta(seconds=30)
    past = email.utils.format_datetime(T0 - timedelta(hours=1), usegmt=True)
    assert parse_retry_after(past, T0) == timedelta(0)
    assert parse_retry_after("soon", T0) is None
    assert parse_retry_after("-5", T0) is None


async def test_rate_limit_spaces_requests_across_keys(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI
) -> None:
    manager.subscribe(LimitedWeather(*LONDON))
    manager.subscribe(LimitedWeather(48.85, 2.35))
    manager.subscribe(LimitedWeather(40.71, -74.0))
    await clock.advance(0)
    assert api.times == [0]
    await clock.advance(30)
    assert api.times == [0, 30]
    await clock.advance(30)
    assert api.times == [0, 30, 60]
    # Each key's own refresh (t=600, 630, 660) still respects the spacing.
    await clock.advance(600)
    assert api.times == [0, 30, 60, 600, 630, 660]


async def test_timeout_keeps_last_known_good_which_then_goes_stale(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI
) -> None:
    sub = manager.subscribe(ExampleWeather(*LONDON))
    await clock.advance(0)
    good = sub.snapshot
    assert good is not None

    api.responder = hang
    await clock.advance(600)  # the refresh starts and hangs
    assert sub.status().state is ProviderState.OK
    await clock.advance(10)  # ExampleWeather.timeout
    status = sub.status()
    assert status.state is ProviderState.ERROR
    assert status.last_error == "timed out after 10s"
    assert status.consecutive_failures == 1
    assert status.last_success == T0
    assert not status.stale
    assert sub.snapshot is good  # last-known-good retained

    await clock.advance(1200)  # now 1810 s old, past stale_after (1800 s)
    assert sub.snapshot is good
    assert good.is_stale(clock.now())
    status = sub.status()
    assert status.state is ProviderState.ERROR
    assert status.stale


async def test_httpx_timeout_is_a_failed_fetch(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI
) -> None:
    def time_out(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=request)

    api.responder = time_out
    sub = manager.subscribe(ExampleWeather(*LONDON))
    await clock.advance(0)
    assert sub.status().last_error == "request timed out (ReadTimeout)"


async def test_stale_state_after_success_when_polling_lags(
    manager: ProviderManager, clock: FakeClock
) -> None:
    sub = manager.subscribe(ExampleWeather(*LONDON))
    await clock.advance(0)
    snapshot = sub.snapshot
    assert snapshot is not None
    assert snapshot.age(clock.now() + timedelta(seconds=1801)) > snapshot.stale_after
    assert snapshot.is_stale(clock.now() + timedelta(seconds=1801))
    assert not snapshot.is_stale(clock.now() + timedelta(seconds=1800))


async def test_validation_failure_is_a_failed_fetch(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI
) -> None:
    calls: list[Snapshot[Reading]] = []
    api.responder = lambda _r: httpx.Response(200, json={"temperature_c": "warm"})
    sub = manager.subscribe(ExampleWeather(*LONDON), on_change=calls.append)
    await clock.advance(0)
    status = sub.status()
    assert status.state is ProviderState.ERROR
    assert status.last_error is not None
    assert status.last_error.startswith("invalid payload: 2 error(s), first at temperature_c")
    assert sub.snapshot is None
    assert calls == []


async def test_error_messages_do_not_leak_request_urls(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI
) -> None:
    api.responder = lambda _r: httpx.Response(401)
    sub = manager.subscribe(ExampleWeather(*LONDON, api_key="hunter2"))
    await clock.advance(0)
    assert "hunter2" in str(api.requests[0][1].url)
    assert sub.status().last_error == "HTTP 401 Unauthorized"


def test_describe_error_truncates_and_names_type() -> None:
    assert describe_error(RuntimeError()) == "RuntimeError"
    assert describe_error(ValueError("x" * 500)) == ("ValueError: " + "x" * 500)[:200]


async def test_user_agent_is_generic(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI
) -> None:
    manager.subscribe(ExampleWeather(*LONDON))
    await clock.advance(0)
    request = api.requests[0][1]
    assert request.headers["user-agent"] == f"PixelHub/{__version__}"
    assert request.headers["accept"] == "application/json"


async def test_change_notification_after_stale_even_if_value_is_unchanged(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI
) -> None:
    calls: list[Snapshot[Reading]] = []
    manager.subscribe(FlakyWeather(*LONDON), on_change=calls.append)
    await clock.advance(0)
    api.responder = lambda _r: httpx.Response(500)
    await clock.advance(1900)  # failing throughout; snapshot is now stale
    api.responder = lambda _r: reading()  # same value as before
    await clock.advance(40)
    assert len(calls) == 2
    assert not calls[1].is_stale(clock.now())


async def test_failing_callback_does_not_stop_others_or_polling(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI, caplog: pytest.LogCaptureFixture
) -> None:
    def explode(_snapshot: Snapshot[Reading]) -> None:
        raise RuntimeError("boom")

    calls: list[Snapshot[Reading]] = []
    manager.subscribe(ExampleWeather(*LONDON), on_change=explode)
    manager.subscribe(ExampleWeather(*LONDON), on_change=calls.append)
    with caplog.at_level(logging.ERROR, logger="pixelhub.providers.manager"):
        await clock.advance(0)
    assert len(calls) == 1
    assert "on_change callback" in caplog.text
    await clock.advance(600)
    assert api.times == [0, 600]


async def test_global_simulation_mode(clock: FakeClock, api: FakeAPI) -> None:
    async with ProviderManager(clock=clock, transport=api.transport(), simulate=True) as m:
        sub = m.subscribe(ExampleWeather(*LONDON))
        await clock.advance(0)
        snapshot = sub.snapshot
        assert snapshot is not None
        assert snapshot.source == SIMULATED
        assert snapshot.simulated
        assert snapshot.value == SimulatedWeather().sample(T0)
        assert sub.status().source == SIMULATED
        assert sub.status().state is ProviderState.OK
        await clock.advance(600)
        assert sub.status().last_success == T0 + timedelta(seconds=600)
    assert api.requests == []


async def test_per_provider_simulation(clock: FakeClock, api: FakeAPI) -> None:
    simulate = {"example-weather"}
    async with ProviderManager(clock=clock, transport=api.transport(), simulate=simulate) as m:
        simulated = m.subscribe(ExampleWeather(*LONDON))
        live = m.subscribe(FlakyWeather(*LONDON))
        await clock.advance(0)
        assert m.is_simulated("example-weather")
        assert not m.is_simulated("flaky-weather")
        assert simulated.snapshot is not None
        assert simulated.snapshot.simulated
        assert live.snapshot is not None
        assert live.snapshot.source == "weather.example.test"
    assert len(api.requests) == 1


async def test_key_cap_evicts_least_recently_used_idle_entries(
    clock: FakeClock, api: FakeAPI
) -> None:
    async with ProviderManager(clock=clock, transport=api.transport(), max_entries=2) as m:
        places = [(1.0, 1.0), (2.0, 2.0), (3.0, 3.0), (4.0, 4.0)]
        subs = [m.subscribe(ExampleWeather(*p)) for p in places[:3]]
        await clock.advance(0)
        assert len(m.statuses()) == 3  # subscribed entries are never evicted
        for sub in subs:
            sub.close()
        m.subscribe(ExampleWeather(*places[3]))
        keys = [s.key for s in m.statuses()]
        assert keys == ["example-weather(3.0, 3.0)", "example-weather(4.0, 4.0)"]
        assert m.snapshot(ProviderKey("example-weather", places[0])) is None


async def test_close_leaves_no_tasks_and_rejects_new_work(clock: FakeClock, api: FakeAPI) -> None:
    api.responder = hang
    m = ProviderManager(clock=clock, transport=api.transport())
    m.start()
    m.subscribe(ExampleWeather(*LONDON))
    m.subscribe(LimitedWeather(*LONDON))
    m.subscribe(LimitedWeather(1.0, 1.0))  # waiting on the rate limiter
    unsubscribed = m.subscribe(FlakyWeather(*LONDON))
    await clock.advance(0)
    unsubscribed.close()  # cancelled but not yet awaited
    await m.aclose()
    await m.aclose()  # idempotent
    assert asyncio.all_tasks() == {asyncio.current_task()}
    with pytest.raises(ProviderClosedError):
        m.subscribe(ExampleWeather(*LONDON))
    with pytest.raises(ProviderClosedError):
        m.start()


async def test_invalid_provider_declarations_are_rejected(manager: ProviderManager) -> None:
    class Inconsistent(ExampleWeather):
        id = "inconsistent"
        stale_after = timedelta(minutes=1)

    with pytest.raises(ValueError, match="stale_after must be at least refresh_interval"):
        manager.subscribe(Inconsistent(*LONDON))

    class Impostor(ExampleWeather):
        pass  # same id as ExampleWeather

    manager.subscribe(ExampleWeather(*LONDON))
    with pytest.raises(ValueError, match="already used by ExampleWeather"):
        manager.subscribe(Impostor(*LONDON))


def test_snapshot_requires_aware_time_and_clamps_negative_age() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        Snapshot(1, T0.replace(tzinfo=None), "live", timedelta(seconds=1))
    snapshot = Snapshot(1, T0, "live", timedelta(seconds=1))
    assert snapshot.age(T0 - timedelta(seconds=5)) == timedelta(0)


async def test_simulation_switches_at_runtime_and_drops_cached_data(
    manager: ProviderManager, api: FakeAPI
) -> None:
    changes: list[str] = []
    sub = manager.subscribe(ExampleWeather(*LONDON), on_change=lambda s: changes.append(s.source))
    await settle()
    assert sub.snapshot is not None
    assert not sub.snapshot.simulated
    assert len(api.requests) == 1

    assert manager.set_simulation(True)
    assert manager.is_simulated("example-weather")
    await settle()
    assert sub.snapshot is not None
    assert sub.snapshot.simulated
    assert sub.status().source == "simulated"
    assert len(api.requests) == 1  # no network while simulated

    assert not manager.set_simulation(True)  # nothing changed
    assert manager.set_simulation(True, {"example-weather": False})  # per-provider override
    await settle()
    assert sub.snapshot is not None
    assert not sub.snapshot.simulated
    assert len(api.requests) == 2
    assert changes == ["weather.example.test", "simulated", "weather.example.test"]


async def test_switching_an_idle_entry_drops_its_cache(manager: ProviderManager) -> None:
    with manager.subscribe(ExampleWeather(*LONDON)) as sub:
        await settle()
        key = sub.key
    manager.set_simulation(True)
    assert manager.snapshot(key) is None
    status = manager.status(key)
    assert status is not None
    assert status.source == "simulated"
    assert status.state == "idle"


async def test_unsubscribing_mid_fetch_still_caches_the_answer(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI
) -> None:
    release = asyncio.Event()

    async def slow(_request: httpx.Request) -> httpx.Response:
        await release.wait()
        return reading(12.0)

    api.responder = slow
    sub = manager.subscribe(ExampleWeather(*LONDON))
    await settle()
    sub.close()  # e.g. a one-frame preview ends while the request is out
    release.set()
    await settle()
    assert manager.snapshot(sub.key) is not None
    status = manager.status(sub.key)
    assert status is not None
    assert status.state == "idle"
    await clock.advance(3600)
    assert len(api.requests) == 1  # stopped polling after that attempt


async def test_changing_credentials_drops_only_dependent_cache_entries(
    manager: ProviderManager, clock: FakeClock, api: FakeAPI
) -> None:
    weather = ExampleWeather(*LONDON)
    a = manager.subscribe(weather, credentials={"station"})
    b = manager.subscribe(weather, credentials={"another"})
    unrelated = manager.subscribe(ExampleWeather(0, 0))
    await clock.advance(0)
    assert len(api.requests) == 2
    a.close()
    b.close()
    other = unrelated.snapshot
    manager.credential_changed("another")
    assert manager.status(a.key) is None
    assert unrelated.snapshot is other
    assert b.snapshot is None
    retry = manager.subscribe(weather, credentials={"another"})
    await clock.advance(0)
    assert len(api.requests) == 3
    assert retry.snapshot is not None
    assert unrelated.snapshot is other
