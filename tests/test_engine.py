from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.displays import VirtualDisplay
from pixelhub.engine import (
    DisplayView,
    Engine,
    EngineClosedError,
    Frame,
    LatestFrameSlot,
    UnsupportedGeometryError,
    next_boundary,
)
from pixelhub.registry import AppRegistry, InstalledApp, UnknownAppError
from pixelhub.sdk import AppPlugin, DisplayMode, HealthState, NoConfig, Preferences, RenderProfile
from tests.fakes import (
    T0,
    BrokenStartApp,
    FailingUpdateApp,
    FakeClock,
    FlakyApp,
    RecordingSink,
    SecondsApp,
    StaticApp,
    manifest,
    settle,
)

if TYPE_CHECKING:
    from pixelhub.sdk import Canvas, RenderContext


class DashboardOnly(AppPlugin[NoConfig]):
    manifest = manifest("dash", display_modes=(DisplayMode.DASHBOARD,), min_width=32)

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        raise AssertionError("never rendered")


def make_engine(*plugins: AppPlugin[Any], clock: FakeClock | None = None) -> Engine:
    registry = AppRegistry({p.manifest.id: InstalledApp(p, "builtin") for p in plugins})
    return Engine(registry, clock=clock or FakeClock(), brightness=80)


@pytest.fixture(autouse=True)
def _reset_events() -> None:
    SecondsApp.events.clear()


def test_next_boundary_is_wall_clock_aligned() -> None:
    assert next_boundary(T0, 1.0).isoformat() == "2026-11-28T12:00:01+00:00"
    assert next_boundary(T0, 0.25).isoformat() == "2026-11-28T12:00:00.500000+00:00"
    exact = next_boundary(T0, 1.0)
    assert next_boundary(exact, 1.0).isoformat() == "2026-11-28T12:00:02+00:00"
    assert next_boundary(T0, 60).isoformat() == "2026-11-28T12:01:00+00:00"


async def test_first_frame_on_attach_then_sleep_until_aligned_boundary() -> None:
    clock = FakeClock()
    app = SecondsApp(NoConfig())
    engine = make_engine(app, clock=clock)
    sink = RecordingSink()
    engine.attach("seconds", 16, 8, sink)
    await settle()
    assert len(sink.frames) == 1
    frame = sink.frames[0]
    assert (frame.app_id, frame.width, frame.height, len(frame.data)) == ("seconds", 16, 8, 384)
    assert frame.rendered_at == T0
    ctx = app.render_requests[0]
    assert (ctx.width, ctx.height, ctx.brightness, ctx.now) == (16, 8, 80, T0)
    session_deadline = next_boundary(T0, 1.0)
    assert session_deadline in clock.deadlines
    await clock.advance(0.7)  # exactly 12:00:01
    assert len(sink.frames) == 2
    assert sink.frames[1].rendered_at == session_deadline
    await engine.shutdown()


async def test_unchanged_frames_are_not_republished() -> None:
    clock = FakeClock()
    engine = make_engine(StaticApp(NoConfig()), clock=clock)
    sink = RecordingSink()
    engine.attach("static", 8, 8, sink)
    await settle()
    for _ in range(5):
        await clock.advance(1.0)
    session = engine.session("static", 8, 8)
    assert session is not None
    assert session.renders == 6
    assert len(sink.frames) == 1
    await engine.shutdown()


async def test_request_render_wakes_session_without_time_passing() -> None:
    clock = FakeClock()
    app = SecondsApp(NoConfig())
    engine = make_engine(app, clock=clock)
    engine.attach("seconds", 8, 8, RecordingSink())
    await settle()
    session = engine.session("seconds", 8, 8)
    assert session is not None
    app.render_requests[-1].request_render()
    await settle()
    assert session.renders == 1  # rate-limited: at most one render per 20 ms
    await clock.advance(0.02)
    assert session.renders == 2
    app.update_requests[-1].request_render()  # from update(): wakes every session of the app
    await clock.advance(0.02)
    assert session.renders == 3
    for _ in range(10):  # a storm of requests within one spacing window renders once
        app.render_requests[-1].request_render()
        await settle()
    await clock.advance(0.02)
    assert session.renders == 4
    await engine.shutdown()


async def test_sessions_are_shared_refcounted_and_stop_when_unused() -> None:
    clock = FakeClock()
    app = SecondsApp(NoConfig())
    engine = make_engine(app, clock=clock)
    first, second, other_size = RecordingSink(), RecordingSink(), RecordingSink()
    a = engine.attach("seconds", 8, 8, first)
    b = engine.attach("seconds", 8, 8, second)
    c = engine.attach("seconds", 16, 8, other_size)
    await settle()
    assert len(engine.sessions()) == 2
    assert SecondsApp.events == ["start"]  # one app instance shared by both sizes
    assert len(second.frames) == 1

    await engine.detach(a)
    await engine.detach(a)  # idempotent
    assert engine.session("seconds", 8, 8) is not None
    await engine.detach(b)
    assert engine.session("seconds", 8, 8) is None
    assert engine.is_running("seconds")
    await engine.detach(c)
    assert engine.sessions() == []
    assert not engine.is_running("seconds")
    assert SecondsApp.events == ["start", "stop"]
    assert clock.deadlines == []  # no session or update loop left sleeping
    assert not first.closed  # detached sinks are not closed by the engine


async def test_late_subscriber_gets_latest_frame_immediately() -> None:
    clock = FakeClock()
    engine = make_engine(SecondsApp(NoConfig()), clock=clock)
    engine.attach("seconds", 8, 8, RecordingSink())
    await settle()
    await clock.advance(1.7)
    late = RecordingSink()
    engine.attach("seconds", 8, 8, late)
    assert [f.rendered_at.second for f in late.frames] == [2]
    await engine.shutdown()


async def test_update_runs_on_refresh_interval_outside_render_path() -> None:
    clock = FakeClock()
    app = SecondsApp(NoConfig())  # refresh_interval=5, frame_interval=1
    engine = make_engine(app, clock=clock)
    engine.attach("seconds", 8, 8, RecordingSink())
    await settle()
    assert app.updates == 1  # initial update before the first render
    for _ in range(10):
        await clock.advance(1.0)
    assert app.updates == 3  # at 12:00:05 and 12:00:10
    await engine.shutdown()


async def test_slow_subscriber_is_bounded_to_latest_frame() -> None:
    clock = FakeClock()
    engine = make_engine(SecondsApp(NoConfig()), clock=clock)
    display = VirtualDisplay(8, 8)
    engine.attach("seconds", 8, 8, display)
    await settle()
    for _ in range(10):
        await clock.advance(1.0)
    assert display.dropped == 10
    frames = display.frames()
    newest = await anext(frames)
    assert newest.rendered_at.second == 10
    await engine.shutdown()
    with pytest.raises(StopAsyncIteration):
        await anext(frames)


async def test_failing_render_is_isolated_and_recovers(caplog: pytest.LogCaptureFixture) -> None:
    clock = FakeClock()
    flaky = FlakyApp(NoConfig())
    engine = make_engine(flaky, SecondsApp(NoConfig()), clock=clock)
    bad, good = RecordingSink(), RecordingSink()
    engine.attach("flaky", 32, 16, bad)
    engine.attach("seconds", 32, 16, good)
    await settle()
    assert bad.frames[-1].error
    health = engine.health("flaky")
    assert health.status is HealthState.DEGRADED
    assert "boom" in (health.message or "")
    for _ in range(3):
        await clock.advance(1.0)
    assert len(bad.frames) == 1  # error card published once, not every frame
    assert caplog.text.count("failed to render") == 1  # logged once, not every frame
    assert len(good.frames) == 4
    assert engine.health("seconds").status is HealthState.OK

    flaky.broken = False
    await clock.advance(1.0)
    assert not bad.frames[-1].error
    assert engine.health("flaky").status is HealthState.OK
    await engine.shutdown()


async def test_failing_start_shows_error_card_and_failed_health() -> None:
    engine = make_engine(BrokenStartApp(NoConfig()))
    sink = RecordingSink()
    attachment = engine.attach("brokenstart", 16, 16, sink)
    await settle()
    assert [f.error for f in sink.frames] == [True]
    health = engine.health("brokenstart")
    assert health.status is HealthState.FAILED
    assert "device missing" in (health.message or "")
    assert not engine.is_running("brokenstart")
    await engine.detach(attachment)
    assert engine.sessions() == []


async def test_failing_update_degrades_health_but_keeps_rendering() -> None:
    clock = FakeClock()
    app = FailingUpdateApp(NoConfig())
    engine = make_engine(app, clock=clock)
    sink = RecordingSink()
    engine.attach("badupdate", 8, 8, sink)
    await settle()
    assert engine.health("badupdate").status is HealthState.OK
    await clock.advance(1.0)
    await clock.advance(1.0)
    assert app.calls == 3
    health = engine.health("badupdate")
    assert health.status is HealthState.DEGRADED
    assert "feed down" in (health.message or "")
    assert len(sink.frames) == 1
    await engine.shutdown()


async def test_attach_validates_app_and_geometry() -> None:
    engine = make_engine(SecondsApp(NoConfig()), DashboardOnly(NoConfig()))
    with pytest.raises(UnknownAppError):
        engine.attach("nope", 8, 8, RecordingSink())
    with pytest.raises(UnsupportedGeometryError, match="does not render to a matrix"):
        engine.attach("dash", 64, 64, RecordingSink())
    with pytest.raises(UnsupportedGeometryError, match="at least 8x8"):
        engine.attach("seconds", 4, 8, RecordingSink())
    assert engine.sessions() == []


async def test_snapshot_and_shutdown_closes_sinks() -> None:
    engine = make_engine(StaticApp(NoConfig()))
    frame = await engine.snapshot("static", 8, 8)
    assert frame.data[:3] == bytes([255, 0, 0])
    assert engine.sessions() == []
    sink = RecordingSink()
    engine.attach("static", 8, 8, sink)
    await settle()
    await engine.shutdown()
    assert sink.closed
    assert engine.sessions() == []
    with pytest.raises(EngineClosedError):
        engine.attach("static", 8, 8, RecordingSink())


async def test_latest_frame_slot() -> None:
    slot = LatestFrameSlot()
    frames = [Frame("a", 1, 1, bytes([i, 0, 0]), T0) for i in range(3)]
    for frame in frames:
        slot.put(frame)
    assert slot.dropped == 2
    assert await slot.get() is frames[2]
    slot.put(frames[0])
    slot.close()
    slot.put(frames[1])  # ignored once closed
    assert slot.closed
    assert await slot.get() is frames[0]  # drained before reporting closed
    assert await slot.get() is None


def test_frame_validates_size_and_encodes_png() -> None:
    with pytest.raises(ValueError, match="expected 12"):
        Frame("a", 2, 2, b"\x00", T0)
    png = Frame("a", 2, 2, bytes(12), T0).to_png()
    assert png.startswith(b"\x89PNG")


async def test_reconfigure_swaps_running_instance_and_keeps_sinks() -> None:
    clock = FakeClock()
    first = SecondsApp(NoConfig())
    engine = make_engine(first, clock=clock)
    sink = RecordingSink()
    engine.attach("seconds", 8, 8, sink)
    await settle()
    replacement = SecondsApp(NoConfig())
    await engine.reconfigure(InstalledApp(replacement, "builtin"))
    await clock.advance(0.02)
    assert SecondsApp.events == ["start", "stop", "start"]
    assert replacement.render_requests  # the new instance renders for the same sink
    assert engine.registry.get("seconds").plugin is replacement
    assert len(engine.sessions()) == 1
    await engine.shutdown()


async def test_reconfigure_idle_app_does_not_start_it() -> None:
    engine = make_engine(SecondsApp(NoConfig()))
    await engine.reconfigure(InstalledApp(SecondsApp(NoConfig()), "builtin"))
    assert SecondsApp.events == []
    assert not engine.is_running("seconds")


async def test_reconfigure_to_failing_start_shows_error_card() -> None:
    class Fragile(BrokenStartApp):
        manifest = manifest("fragile")

    class Healthy(StaticApp):
        manifest = manifest("fragile")

    errors: list[tuple[str, str]] = []
    registry = AppRegistry({"fragile": InstalledApp(Healthy(NoConfig()), "builtin")})
    clock = FakeClock()
    engine = Engine(registry, clock=clock, on_error=lambda app, msg: errors.append((app, msg)))
    sink = RecordingSink()
    attachment = engine.attach("fragile", 8, 8, sink)
    await settle()
    assert not sink.frames[-1].error
    await engine.reconfigure(InstalledApp(Fragile(NoConfig()), "builtin"))
    await clock.advance(0.02)
    assert sink.frames[-1].error
    assert engine.health("fragile").status is HealthState.FAILED
    assert errors == [("fragile", "start failed: OSError('device missing')")]
    await engine.detach(attachment)  # no stop() on an instance that never started
    assert engine.sessions() == []


async def test_render_errors_are_reported_once() -> None:
    errors: list[tuple[str, str]] = []
    registry = AppRegistry({"flaky": InstalledApp(FlakyApp(NoConfig()), "builtin")})
    clock = FakeClock()
    engine = Engine(registry, clock=clock, on_error=lambda app, msg: errors.append((app, msg)))
    engine.attach("flaky", 8, 8, RecordingSink())
    await settle()
    await clock.advance(1)
    await clock.advance(1)
    assert errors == [("flaky", "render failed: RuntimeError('boom')")]
    await engine.shutdown()


async def test_brightness_and_preferences_reach_render_context() -> None:
    clock = FakeClock()
    app = SecondsApp(NoConfig())
    engine = make_engine(app, clock=clock)
    engine.attach("seconds", 8, 8, RecordingSink())
    await settle()
    preferences = Preferences(hour_format=12, units="imperial")
    engine.set_brightness(25)
    engine.set_preferences(preferences)
    await clock.advance(0.02)
    ctx = app.render_requests[-1]
    assert (ctx.brightness, ctx.preferences) == (25, preferences)
    assert engine.brightness == 25
    await engine.shutdown()


async def test_paper_sleeps_until_hint_but_wakes_on_change() -> None:
    class Calm(StaticApp):
        manifest = manifest(
            "calm", frame_interval=0.125, profiles=(RenderProfile.MATRIX, RenderProfile.EINK)
        )

        def next_change(self, ctx: RenderContext) -> datetime:
            return next_boundary(ctx.now, 120)

    clock = FakeClock()
    engine = make_engine(Calm(NoConfig()), clock=clock)
    engine.attach_view("calm", DisplayView(792, 272, RenderProfile.EINK), RecordingSink())
    engine.attach("calm", 128, 64, RecordingSink())
    await settle()
    paper = engine.session("calm", 792, 272, RenderProfile.EINK)
    led = engine.session("calm", 128, 64)
    assert paper
    assert led
    try:
        for _ in range(8):
            await clock.advance(0.125)
        assert led.renders == 9
        assert paper.renders == 1
        engine.request_render_all()
        await settle()
        assert paper.renders == 2
        await clock.advance(59)
        assert paper.renders == 3
    finally:
        await engine.shutdown()


async def test_invalid_paper_hints_do_not_stop_retries() -> None:
    class InvalidHint(StaticApp):
        manifest = manifest(
            "invalid", frame_interval=1.0, profiles=(RenderProfile.MATRIX, RenderProfile.EINK)
        )

        def next_change(self, ctx: RenderContext) -> datetime:
            raise ValueError("missing reading")

    clock = FakeClock()
    engine = make_engine(InvalidHint(NoConfig()), clock=clock)
    attachment = engine.attach_view(
        "invalid", DisplayView(792, 272, RenderProfile.EINK), RecordingSink()
    )
    try:
        await settle()
        assert engine.next_change(attachment) is None
        session = engine.session("invalid", 792, 272, RenderProfile.EINK)
        assert session
        await clock.advance(1)
        assert session.renders == 2
    finally:
        await engine.shutdown()
