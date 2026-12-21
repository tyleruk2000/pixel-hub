"""Test patterns for checking panels, wiring, colour order and geometry."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from pixelhub.apps.native import PROFILES, MinutePage
from pixelhub.render.color import BLACK, BLUE, CYAN, GREEN, MAGENTA, RED, WHITE, YELLOW, scale
from pixelhub.sdk import (
    Align,
    AppCategory,
    AppManifest,
    Canvas,
    RenderContext,
    RenderProfile,
    load_font,
)
from pixelhub.sdk.hires import Metrics, style_for
from pixelhub.sdk.page import draw_page
from pixelhub.sdk.panels import big_number, stack
from pixelhub.sdk.vector import Pattern as Hatch
from pixelhub.sdk.vector import Pen

FRAME_INTERVAL = 0.1
PANEL = 64
"""Edge length of one HUB75 panel; the grid marks these seams."""
GRID_STEP = 8
GRID_DIM = (40, 40, 40)
SEAM = (255, 40, 40)


class Pattern(StrEnum):
    BARS = "bars"
    RED = "red"
    GREEN = "green"
    BLUE = "blue"
    WHITE = "white"
    GRID = "grid"
    GRADIENT = "gradient"
    WALK = "walk"


class TestPatternConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pattern: Pattern = Pattern.BARS
    cycle: list[Pattern] = Field(
        default_factory=list,
        description="If not empty, show these patterns in turn instead of 'pattern'",
    )
    cycle_seconds: float = Field(default=5.0, ge=1.0, le=3600.0)
    walk_rate: float = Field(
        default=10.0,
        gt=0,
        le=1 / FRAME_INTERVAL,
        description="Pixels per second for the 'walk' pattern (at most one per frame)",
    )


class TestPatternApp(MinutePage[TestPatternConfig]):
    manifest = AppManifest(
        profiles=PROFILES,
        category=AppCategory.DIAGNOSTICS,
        id="testpattern",
        name="Test pattern",
        description="Colour bars, solid fills, panel grid, gradients and a pixel walk.",
        icon="grid",
        version="1.0.0",
        author="PixelHub",
        min_width=8,
        min_height=8,
        frame_interval=FRAME_INTERVAL,
    )
    Config = TestPatternConfig

    def state(self) -> dict[str, Any]:
        return self.config.model_dump(mode="json")

    def _current(self, epoch_seconds: float) -> Pattern:
        if not self.config.cycle:
            return self.config.pattern
        index = int(epoch_seconds // self.config.cycle_seconds) % len(self.config.cycle)
        return self.config.cycle[index]

    def _proof(self, canvas: Canvas, ctx: RenderContext) -> None:
        # Paper can't show RGB channels or pixel walks. Use a fixed registration
        # target with single-dot lines, alternating fills and the true dimensions.
        style = style_for(ctx)
        m = Metrics.of(canvas.width, canvas.height)
        body = draw_page(
            canvas, ctx, style, title="Panel test", context="Monochrome", footer="Registration"
        )
        canvas.rect(0, 0, canvas.width, canvas.height, style.text)
        for x in range(0, canvas.width, 8):
            canvas.vline(x, 0, 5, style.text)
            canvas.vline(x, canvas.height - 5, 5, style.text)
        for y in range(0, canvas.height, 8):
            canvas.hline(0, y, 5, style.text)
            canvas.hline(canvas.width - 5, y, 5, style.text)
        label, bands = stack(body, [1.0, 1.4], gap=m.gap)
        big_number(
            canvas,
            style,
            label,
            f"{canvas.width} x {canvas.height}",
            max_size=m.em * 5,
            align=Align.CENTER,
        )
        tests = [Hatch.DOTS, Hatch.GRID, Hatch.DIAGONAL, Hatch.CROSS, Hatch.CHECKER, None]
        with Pen(canvas, style) as pen:
            for rect, pattern in zip(
                stack(bands, [1.0] * len(tests), gap=2, vertical=m.tall), tests, strict=True
            ):
                pen.rect(rect, fill=style.text, pattern=pattern)

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is RenderProfile.EINK:
            self._proof(canvas, ctx)
            return
        seconds = ctx.now.timestamp()
        pattern = self._current(seconds)
        if pattern is Pattern.BARS:
            _bars(canvas)
        elif pattern is Pattern.GRID:
            _grid(canvas)
        elif pattern is Pattern.GRADIENT:
            _gradient(canvas)
        elif pattern is Pattern.WALK:
            index = int(seconds * self.config.walk_rate) % (canvas.width * canvas.height)
            canvas.pixel(index % canvas.width, index // canvas.width, WHITE)
        else:
            canvas.fill(_SOLIDS[pattern])


_SOLIDS = {Pattern.RED: RED, Pattern.GREEN: GREEN, Pattern.BLUE: BLUE, Pattern.WHITE: WHITE}
_BARS = (WHITE, YELLOW, CYAN, GREEN, MAGENTA, RED, BLUE, BLACK)


def _bars(canvas: Canvas) -> None:
    """Eight vertical bars; widths differ by at most one pixel."""
    for i, color in enumerate(_BARS):
        left = canvas.width * i // len(_BARS)
        right = canvas.width * (i + 1) // len(_BARS)
        canvas.rect(left, 0, right - left, canvas.height, color, filled=True)


def _grid(canvas: Canvas) -> None:
    """An 8 px grid, red seams between 64 px panels, a white border and the size."""
    for x in range(GRID_STEP, canvas.width, GRID_STEP):
        canvas.vline(x, 0, canvas.height, GRID_DIM)
    for y in range(GRID_STEP, canvas.height, GRID_STEP):
        canvas.hline(0, y, canvas.width, GRID_DIM)
    for x in range(PANEL, canvas.width, PANEL):
        canvas.vline(x - 1, 0, canvas.height, SEAM)
        canvas.vline(x, 0, canvas.height, SEAM)
    for y in range(PANEL, canvas.height, PANEL):
        canvas.hline(0, y - 1, canvas.width, SEAM)
        canvas.hline(0, y, canvas.width, SEAM)
    canvas.rect(0, 0, canvas.width, canvas.height, WHITE)
    font = load_font("5x8")
    label = f"{canvas.width}x{canvas.height}"
    if font.text_width(label) + 4 <= canvas.width and font.line_height + 4 <= canvas.height:
        top = (canvas.height - font.line_height) // 2
        width = font.text_width(label)
        canvas.rect(
            (canvas.width - width) // 2 - 1,
            top - 1,
            width + 2,
            font.line_height + 2,
            BLACK,
            filled=True,
        )
        canvas.text(canvas.width // 2, top, label, font, WHITE, align=Align.CENTER)


def _gradient(canvas: Canvas) -> None:
    """Four horizontal bands (red, green, blue, white) ramping from black to full."""
    bands = (RED, GREEN, BLUE, WHITE)
    span = max(canvas.width - 1, 1)
    for i, color in enumerate(bands):
        top = canvas.height * i // len(bands)
        bottom = canvas.height * (i + 1) // len(bands)
        for x in range(canvas.width):
            canvas.vline(x, top, bottom - top, scale(color, x / span))
