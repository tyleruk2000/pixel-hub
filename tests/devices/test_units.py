"""Unit tests: capabilities, profiles, pairing, link status, push stream, rate limits."""

from __future__ import annotations

import asyncio
import json
import random
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from pixelhub.devices.capabilities import parse_capabilities
from pixelhub.devices.encode import KEYFRAME, REGION, unpack_header
from pixelhub.devices.link import DeviceLink, clamp_next_poll
from pixelhub.devices.pairing import (
    CODE_ALPHABET,
    MAX_PENDING,
    Approved,
    Pairing,
    PairingError,
    normalise_code,
)
from pixelhub.devices.profiles import (
    BUILTIN_PROFILES,
    UnknownProfileError,
    parse_profile,
    render_profile_for,
)
from pixelhub.devices.push import ACK_TIMEOUT_S, PushStream, StreamSettings
from pixelhub.devices.ratelimit import RateLimiter
from pixelhub.devices.virtual import failed_wake_sleep, reconnect_delay
from pixelhub.sdk import RenderProfile
from tests.fakes import T0

EXAMPLES = Path(__file__).resolve().parents[2] / "protocol" / "v1" / "examples"


class Ticker:
    """A monotonic clock moved by hand."""

    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


# -- capabilities and profiles -----------------------------------------------------------


@pytest.mark.parametrize("name", ["capabilities.eink", "capabilities.lcd"])
def test_examples_parse(name: str) -> None:
    document = json.loads((EXAMPLES / f"{name}.json").read_text())
    assert parse_capabilities(document).model_dump(mode="json") == document


def test_capabilities_reject_coercion_and_bad_values() -> None:
    document = json.loads((EXAMPLES / "capabilities.lcd.json").read_text())
    for field, value in [
        ("native_width", "800"),
        ("native_width", 0),
        ("native_width", 4097),
        ("brightness_control", 1),
        ("technology", "plasma"),
        ("id", "has space"),
        ("pixel_formats", ["RGB565", "RGB565"]),
        ("orientations", []),
    ]:
        with pytest.raises(ValidationError):
            parse_capabilities({**document, field: value})
    assert parse_capabilities({**document, "orientations": [0, 45]}).orientations == (0,)


def test_profiles() -> None:
    ids = [p.id for p in BUILTIN_PROFILES]
    assert {"led-128x64", "eink-792x272", "lcd-800x480", "amoled-240x536"} <= set(ids)
    paper = parse_profile("eink-792x272-portrait")
    assert (paper.orientation, paper.capabilities.logical_size(90)) == (90, (272, 792))
    custom = parse_profile("lcd-1024x600")
    assert custom.capabilities.native_size == (1024, 600)
    for bad in ("lcd-0x10", "tv-100x100", "lcd-4x4", "eink-792x272;drop"):
        with pytest.raises(UnknownProfileError):
            parse_profile(bad)
    profiles = {p.id: render_profile_for(p.capabilities) for p in BUILTIN_PROFILES}
    assert profiles["led-128x64"] is RenderProfile.MATRIX
    assert profiles["oled-128x64"] is RenderProfile.MATRIX
    assert profiles["eink-792x272"] is RenderProfile.EINK
    assert profiles["lcd-800x480"] is RenderProfile.COLOUR
    assert profiles["amoled-240x536"] is RenderProfile.COLOUR


# -- pairing -----------------------------------------------------------------------------


def test_pairing_codes_limits_and_expiry() -> None:
    now = [T0]
    tick = Ticker()
    pairing = Pairing(lambda: now[0], tick)
    caps = parse_profile("eink-792x272").capabilities
    entries = []
    for n in range(MAX_PENDING):
        tick.t += 60  # stay under the per-address rate limit
        entry, secret = pairing.register(caps, f"10.0.0.{n // 4}")
        assert len(secret) == 43
        assert set(entry.code) <= set(CODE_ALPHABET)
        entries.append(entry)
    assert len({e.code for e in entries}) == MAX_PENDING
    tick.t += 60
    with pytest.raises(PairingError, match="too many devices"):
        pairing.register(caps, "10.0.0.99")
    now[0] += timedelta(seconds=601)
    assert pairing.pending() == []
    entry, _ = pairing.register(caps, "10.0.0.99")
    assert pairing.find_code(entry.code.lower()[:3] + " - " + entry.code[3:]) is entry
    assert normalise_code("k7q-m4r") == "K7QM4R"


def test_token_is_delivered_once() -> None:
    tick = Ticker()
    pairing = Pairing(lambda: T0, tick)
    entry, secret = pairing.register(parse_profile("lcd-800x480").capabilities, "a")
    pairing.approve(entry, Approved("phd1_x", "dev_1", "Desk", "dev_abcdefgh"))
    assert pairing.poll(entry.pairing_id, secret, "b").state == "collected"
    assert pairing.take_token(entry) == "phd1_x"
    tick.t += 10
    with pytest.raises(PairingError) as again:
        pairing.poll(entry.pairing_id, secret, "c")
    assert again.value.status == 410
    assert entry.collected_by == "b"


def test_register_rate_limit_and_per_address_cap() -> None:
    tick = Ticker()
    pairing = Pairing(lambda: T0, tick)
    caps = parse_profile("lcd-800x480").capabilities
    entries = [pairing.register(caps, "a")[0] for _ in range(4)]
    with pytest.raises(PairingError) as capped:
        pairing.register(caps, "a")
    assert capped.value.code == "pending_limit"
    for entry in entries:
        pairing.reject(entry.pairing_id)
    pairing.register(caps, "a")  # the sixth request this minute
    with pytest.raises(PairingError) as limited:
        pairing.register(caps, "a")
    assert limited.value.code == "rate_limited"
    assert limited.value.retry_after == pytest.approx(10.0)


def test_rate_limiter_buckets_are_bounded() -> None:
    tick = Ticker()
    limiter = RateLimiter(1, 1, 2, tick, max_keys=3)
    assert limiter.take("a") is None
    assert limiter.take("a") is None
    wait = limiter.take("a")
    assert wait == pytest.approx(1.0)
    tick.t += 1
    assert limiter.take("a") is None
    for key in "bcde":
        limiter.take(key)
    assert len(limiter._buckets) == 3


# -- link status (§5.6) --------------------------------------------------------------------


def test_pull_device_online_sleeping_offline() -> None:
    link = DeviceLink("dev_x", Ticker())
    assert link.status(T0) == "offline"
    link.contact(T0, "10.0.0.5")
    link.schedule_next(T0, 300)
    assert link.status(T0 + timedelta(seconds=59)) == "online"
    assert link.status(T0 + timedelta(seconds=61)) == "sleeping"
    assert link.status(T0 + timedelta(seconds=300 + 30)) == "sleeping"  # within grace
    offline_at = link.offline_at()
    assert offline_at == T0 + timedelta(seconds=300 + 600 + 30)
    assert link.status(offline_at) == "sleeping"
    assert link.status(offline_at + timedelta(seconds=1)) == "offline"


def test_push_device_status_follows_the_socket() -> None:
    link = DeviceLink("dev_x", Ticker())
    link.contact(T0, None)
    link.socket_open = True
    assert link.status(T0 + timedelta(hours=1)) == "online"
    link.socket_open = False
    link.socket_closed_at = T0 + timedelta(hours=1)
    assert link.status(T0 + timedelta(hours=1, seconds=59)) == "online"
    assert link.status(T0 + timedelta(hours=1, seconds=61)) == "offline"


def test_next_poll_clamps() -> None:
    assert clamp_next_poll(22.4, 5, 300) == 23
    assert clamp_next_poll(0.5, 5, 300) == 5
    assert clamp_next_poll(10_000, 5, 300) == 300
    assert clamp_next_poll(0.1, 0, 60) == 1


def test_device_backoff() -> None:
    rng = random.Random(1)  # noqa: S311 - jitter, not secrets
    delays = [reconnect_delay(n, rng) for n in range(10)]
    assert 0.5 <= delays[0] <= 1
    assert 2 <= delays[2] <= 4
    assert 30 <= delays[9] <= 60
    assert failed_wake_sleep(0, 300) == 60
    assert failed_wake_sleep(1, 300) == 120
    assert failed_wake_sleep(9, 300) == 300


# -- push stream (§6.6) --------------------------------------------------------------------


def _settings(**changes: object) -> StreamSettings:
    return replace(StreamSettings("RGB565", "none", 15, 4096, 1000.0), **changes)  # type: ignore[arg-type]


def _frame(x: int) -> Image.Image:
    image = Image.new("RGB", (64, 32))
    image.paste((255, 255, 255), (x, 4, x + 4, 8))
    return image


async def test_latest_wins_and_one_frame_per_credit() -> None:
    ids = iter(range(1, 100))
    stream = PushStream(_settings(), window=1, next_frame_id=lambda: next(ids), monotonic=Ticker())
    stream.offer(_frame(0))
    first = await stream.next_frame()
    assert (first.frame_id, first.keyframe) == (1, True)
    for x in (8, 16, 24):  # no credit: only the newest is kept
        stream.offer(_frame(x))
    assert stream.superseded == 2
    waiting = asyncio.ensure_future(stream.next_frame())
    await asyncio.sleep(0)
    assert not waiting.done()  # zero credits: nothing starts
    assert stream.ack(1, error=False)
    second = await waiting
    header = unpack_header(second.messages[0])
    assert (header.type, header.frame_id) == (REGION, 2)
    assert (header.x, header.w) == (0, 28)  # covers old box at 0 and newest at 24
    assert stream.credits == 0
    assert stream.ack(2, error=False)
    assert not stream.ack(2, error=False)  # nothing in flight: an ack of nothing is ignored
    assert stream.credits == 1  # never above the window


async def test_error_ack_forces_a_keyframe_and_timeouts_are_reported() -> None:
    tick = Ticker()
    ids = iter(range(1, 100))
    stream = PushStream(_settings(), window=2, next_frame_id=lambda: next(ids), monotonic=tick)
    stream.offer(_frame(0))
    await stream.next_frame()
    stream.sent()
    assert stream.ack_deadline() == tick.t + ACK_TIMEOUT_S
    stream.ack(1, error=True)
    again = await stream.next_frame()
    assert unpack_header(again.messages[0]).type == KEYFRAME
    assert stream.ack_deadline() is not None


async def test_unchanged_frames_are_not_sent_and_pacing_applies() -> None:
    tick = Ticker()
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        tick.t += seconds

    ids = iter(range(1, 100))
    stream = PushStream(
        _settings(max_frame_rate=2.0, bandwidth_bps=8 * 1000),
        window=4,
        next_frame_id=lambda: next(ids),
        monotonic=tick,
        sleep=sleep,
    )
    stream.offer(_frame(0))
    await stream.next_frame()
    stream.offer(_frame(0))  # identical: dropped, nothing to send
    stream.offer(_frame(10))
    await stream.next_frame()
    assert slept == [pytest.approx(0.5)]  # 2 frames per second
    await stream.pace(2000)
    assert slept[-1] == pytest.approx(1.0)  # 16000 bits at 8000 bit/s, one second banked
