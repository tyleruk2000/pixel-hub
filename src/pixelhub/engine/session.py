"""A render session: one app rendered at one size for a set of sinks."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING

from PIL import ImageOps

from pixelhub.engine.error_card import render_error_card
from pixelhub.engine.frame import Frame, FrameSink
from pixelhub.engine.runtime import AppStartError, next_boundary
from pixelhub.engine.tasks import cancel_and_wait, spawn
from pixelhub.render import Canvas
from pixelhub.render.themes import PanelTheme, themed
from pixelhub.sdk import RenderContext, RenderProfile
from pixelhub.sdk.manifest import MIN_FRAME_INTERVAL

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.clock import Clock
    from pixelhub.engine.runtime import AppRuntime, RenderEnvironment
    from pixelhub.sdk import DisplayCapabilities

log = logging.getLogger(__name__)

MIN_RENDER_SPACING = timedelta(seconds=MIN_FRAME_INTERVAL)


@dataclass(frozen=True, slots=True)
class SessionKey:
    app_id: str
    width: int
    height: int
    profile: RenderProfile = RenderProfile.MATRIX
    instance: AppRuntime | None = field(default=None, repr=False)
    """Only custom display settings need their own app and render session."""
    show_announcement: bool = True
    """Apply the main scheduler's announcement overlay to this session."""
    theme: PanelTheme | None = None


class RenderSession:
    """Renders on wall-clock-aligned frame boundaries or on request; publishes on change.

    The first frame is rendered as soon as the app has started. After that the
    session sleeps until the next multiple of ``manifest.frame_interval`` (or a
    ``request_render``), renders, and publishes only if the bytes changed. Render
    exceptions are contained here: the app's health is marked degraded and an
    error card is published instead.
    """

    def __init__(
        self,
        key: SessionKey,
        runtime: AppRuntime,
        clock: Clock,
        env: RenderEnvironment,
        capabilities: DisplayCapabilities | None = None,
    ) -> None:
        self.key = key
        self._capabilities = capabilities
        self._runtime = runtime
        self._clock = clock
        self._env = env
        self._sinks: list[FrameSink] = []
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._acquired = False
        self.latest: Frame | None = None
        self.renders = 0
        """Number of render passes, published or not (for diagnostics and tests)."""

    @property
    def sink_count(self) -> int:
        return len(self._sinks)

    def add_sink(self, sink: FrameSink) -> None:
        self._sinks.append(sink)
        if self.latest is not None:
            self._deliver(sink, self.latest)

    def remove_sink(self, sink: FrameSink) -> bool:
        """Remove ``sink``; False if it was not attached."""
        if sink not in self._sinks:
            return False
        self._sinks.remove(sink)
        return True

    def wake(self) -> None:
        self._wake.set()

    def start(self) -> None:
        k = self.key
        name = f"pixelhub-session-{k.app_id}-{k.width}x{k.height}-{k.profile}"
        self._task = spawn(self._run(), name=name)

    async def stop(self) -> None:
        """Stop rendering, release the app, and close any sinks still attached."""
        if self._task is not None:
            task, self._task = self._task, None
            await cancel_and_wait(task)
        if self._acquired:
            self._acquired = False
            await self._runtime.release(self.wake)
        for sink in self._sinks:
            sink.close()
        self._sinks.clear()

    async def _run(self) -> None:
        try:
            await self._runtime.acquire(self.wake)
        except AppStartError:
            self._publish(self._error_frame(self._clock.now()))
            return
        self._acquired = True
        interval = self._runtime.app.manifest.frame_interval
        while True:
            rendered_at = self._render()
            await self._wait(next_boundary(self._clock.now(), interval))
            # A request_render() storm must not spin the event loop: cap the rate.
            await self._clock.sleep_until(rendered_at + MIN_RENDER_SPACING)

    async def _wait(self, deadline: datetime) -> None:
        sleeper = asyncio.ensure_future(self._clock.sleep_until(deadline))
        woken = asyncio.ensure_future(self._wake.wait())
        try:
            await asyncio.wait({sleeper, woken}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            sleeper.cancel()
            woken.cancel()

    def _render(self) -> datetime:
        self._wake.clear()
        self.renders += 1
        now = self._clock.now()
        k = self.key
        if self._runtime.failed:
            self._publish(self._error_frame(now))
            return now
        ctx = self.context(now)
        canvas = Canvas(k.width, k.height)
        try:
            self._runtime.app.plugin.render(canvas, ctx)
            theme = k.theme or self._env.theme
            if (
                theme != "instrument"
                and k.profile != RenderProfile.EINK
                and k.app_id not in {"testpattern", "alert"}
            ):
                canvas.image.paste(themed(canvas.image, theme))
            if k.show_announcement and self._env.overlay is not None:
                self._env.overlay(canvas, ctx, k.app_id)
        except Exception as exc:
            if self._runtime.record_render(exc):
                log.exception(
                    "app %s failed to render at %dx%d",
                    k.app_id,
                    k.width,
                    k.height,
                    extra={"app_id": k.app_id},
                )
            self._publish(self._error_frame(now))
            return now
        self._runtime.record_render(None)
        self._publish(Frame(k.app_id, k.width, k.height, canvas.to_bytes(), now))
        return now

    def context(self, now: datetime) -> RenderContext:
        k, env = self.key, self._env
        return RenderContext(
            now,
            k.width,
            k.height,
            env.brightness,
            self.wake,
            env.preferences,
            profile=k.profile,
            capabilities=self._capabilities,
        )

    def _error_frame(self, now: datetime) -> Frame:
        k = self.key
        image = render_error_card(k.width, k.height, k.app_id).image
        if k.profile is RenderProfile.EINK:
            image = ImageOps.invert(image)  # ink on paper, like every e-paper layout
        return Frame(k.app_id, k.width, k.height, image.tobytes(), now, error=True)

    def _publish(self, frame: Frame) -> None:
        if self.latest is not None and self.latest.data == frame.data:
            return
        self.latest = frame
        for sink in list(self._sinks):
            self._deliver(sink, frame)

    @staticmethod
    def _deliver(sink: FrameSink, frame: Frame) -> None:
        try:
            sink.submit(frame)
        except Exception:
            log.exception("display sink %r rejected a frame", sink)
