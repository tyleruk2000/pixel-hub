"""Test doubles: a manually advanced clock, recording sinks and small apps."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any, ClassVar

from pixelhub.engine import Frame
from pixelhub.sdk import (
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    HealthStatus,
    NoConfig,
    RenderContext,
    UpdateContext,
)

T0 = datetime.fromisoformat("2026-11-28T12:00:00.300+00:00")


async def settle(rounds: int = 25) -> None:
    """Let every ready task run (no real time passes)."""
    for _ in range(rounds):
        await asyncio.sleep(0)


class FakeClock:
    """Time moves only when ``advance`` is called."""

    def __init__(self, start: datetime = T0) -> None:
        self._now = start
        self._sleepers: list[tuple[datetime, asyncio.Future[None]]] = []

    def now(self) -> datetime:
        return self._now

    @property
    def deadlines(self) -> list[datetime]:
        return sorted(d for d, f in self._sleepers if not f.done())

    async def sleep_until(self, deadline: datetime) -> None:
        if deadline <= self._now:
            return
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        entry = (deadline, future)
        self._sleepers.append(entry)
        try:
            await future
        finally:
            self._sleepers.remove(entry)

    async def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)
        for deadline, future in list(self._sleepers):
            if deadline <= self._now and not future.done():
                future.set_result(None)
        await settle()


class RecordingSink:
    def __init__(self) -> None:
        self.frames: list[Frame] = []
        self.closed = False

    def submit(self, frame: Frame) -> None:
        self.frames.append(frame)

    def close(self) -> None:
        self.closed = True


def manifest(app_id: str, **overrides: Any) -> AppManifest:
    fields: dict[str, Any] = {"id": app_id, "name": app_id.title(), "version": "1.0.0"}
    fields.update(overrides)
    return AppManifest(**fields)


class StaticApp(AppPlugin[NoConfig]):
    """Always draws the same thing."""

    manifest = manifest("static", frame_interval=1.0)

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        canvas.pixel(0, 0, (255, 0, 0))


class SecondsApp(AppPlugin[NoConfig]):
    """Draws a pixel whose position depends on the current second; records lifecycle."""

    manifest = manifest("seconds", frame_interval=1.0, refresh_interval=5.0)
    events: ClassVar[list[str]] = []

    def __init__(self, config: NoConfig) -> None:
        super().__init__(config)
        self.updates = 0
        self.render_requests: list[RenderContext] = []
        self.update_requests: list[UpdateContext] = []

    async def start(self, ctx: AppContext) -> None:
        self.events.append("start")

    async def stop(self) -> None:
        self.events.append("stop")

    async def update(self, ctx: UpdateContext) -> None:
        self.updates += 1
        self.update_requests.append(ctx)

    def state(self) -> dict[str, Any]:
        return {"updates": self.updates}

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        self.render_requests.append(ctx)
        second = ctx.now.second
        canvas.pixel(second % canvas.width, 0, (255, 255, 255))


class FlakyApp(AppPlugin[NoConfig]):
    """Raises in render while ``broken`` is set."""

    manifest = manifest("flaky", frame_interval=1.0)

    def __init__(self, config: NoConfig) -> None:
        super().__init__(config)
        self.broken = True

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if self.broken:
            raise RuntimeError("boom")
        canvas.fill((0, 0, 255))


class BrokenStartApp(AppPlugin[NoConfig]):
    manifest = manifest("brokenstart")

    async def start(self, ctx: AppContext) -> None:
        raise OSError("device missing")

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        canvas.fill((0, 255, 0))


class FailingUpdateApp(AppPlugin[NoConfig]):
    manifest = manifest("badupdate", refresh_interval=1.0)

    def __init__(self, config: NoConfig) -> None:
        super().__init__(config)
        self.calls = 0

    async def update(self, ctx: UpdateContext) -> None:
        self.calls += 1
        if self.calls > 1:
            raise ValueError("feed down")

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        canvas.fill((1, 2, 3))

    def health(self) -> HealthStatus:
        return HealthStatus.ok()
