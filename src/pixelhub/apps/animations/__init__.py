"""Animations & screensavers: original, deterministic pixel animations.

Every frame is a function of ``ctx.now`` (quantised to the chosen frame rate), so the
same instant always gives the same picture. The engine calls ``render`` at up to
20 fps (the manifest's ``frame_interval``); at a lower configured rate a repeated
frame number just pastes the cached picture, so CPU use follows the chosen rate.
Colour screens draw their own scenes at up to 15 fps. Paper holds a static print.
Raspberry Pi Zero 2 W performance has not been measured. Start with 5 fps there.
"""

from __future__ import annotations

from typing import Any, Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from pixelhub.apps.animations.fields import plasma, rain, starfield
from pixelhub.apps.animations.life import Life, draw_life
from pixelhub.apps.animations.motion import bounce, fireworks
from pixelhub.apps.animations.native import native_frame
from pixelhub.apps.native import PROFILES, MinutePage, paper_time
from pixelhub.render.color import scale
from pixelhub.sdk import (
    RGB,
    AppCategory,
    AppManifest,
    Canvas,
    ColorValue,
    RenderContext,
    RenderProfile,
    load_font,
)
from pixelhub.sdk.page import apply_burn_in_shift

Scene = Literal["starfield", "plasma", "rain", "bounce", "life", "fireworks"]
SCENES: tuple[Scene, ...] = ("starfield", "plasma", "rain", "bounce", "life", "fireworks")
MAX_FPS = 20
CLOCK_BACKING: RGB = (0, 0, 0)


class AnimationsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    animation: Scene | Literal["cycle"] = Field(
        default="cycle", description="One animation, or 'cycle' through them all"
    )
    cycle_minutes: int = Field(default=3, ge=1, le=120, description="Minutes per animation")
    fps: Literal[5, 10, 20] = Field(
        default=10,
        description="Frames per second. Higher is smoother but uses more CPU (20 fps is "
        "fine on a desktop; prefer 5-10 on a Raspberry Pi Zero)",
    )
    clock: Literal["none", "corner", "center"] = Field(
        default="none", description="Show the time over the animation"
    )
    clock_color: ColorValue = (220, 220, 220)
    hour_format: Literal[12, 24] | None = Field(
        default=None, description="12 or 24. Empty follows the system setting."
    )
    wordmark: str = Field(
        default="PIXELHUB", min_length=1, max_length=12, description="Text the bounce scene moves"
    )
    palette: Literal["sunset", "ocean", "aurora", "ember"] = Field(
        default="sunset", description="Plasma colours"
    )


def scene_at(config: AnimationsConfig, timestamp: float) -> Scene:
    if config.animation != "cycle":
        return config.animation
    return SCENES[int(timestamp // (config.cycle_minutes * 60)) % len(SCENES)]


class AnimationsApp(MinutePage[AnimationsConfig]):
    manifest = AppManifest(
        profiles=PROFILES,
        id="animations",
        name="Animations",
        description="Screensavers: starfield, plasma, glyph rain, bouncing wordmark, Game of "
        "Life and fireworks, with an optional clock.",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.OTHER,
        icon_art=("#.....#", "...#...", ".#...#.", "..#.#..", "#..#..#", "..#.#..", ".#...#."),
        min_width=32,
        min_height=16,
        frame_interval=1 / MAX_FPS,
    )
    Config = AnimationsConfig

    def __init__(self, config: AnimationsConfig) -> None:
        super().__init__(config)
        self._life = Life()
        self._native_cached: tuple[tuple[object, ...], Image.Image] | None = None
        self._cached: tuple[tuple[int, int, int], Image.Image] | None = None

    def state(self) -> dict[str, Any]:
        return {"animation": self.config.animation, "fps": self.config.fps}

    def _native(self, canvas: Canvas, ctx: RenderContext) -> None:
        rate = min(self.config.fps, 15)
        frame = int(ctx.now.timestamp() * rate)
        key = (frame, canvas.width, canvas.height, ctx.profile, ctx.preferences, ctx.capabilities)
        if self._native_cached is not None and self._native_cached[0] == key:
            canvas.image.paste(self._native_cached[1])
            return
        t = frame / rate if ctx.profile is RenderProfile.COLOUR else 0.0
        scene = scene_at(self.config, t)
        native_frame(canvas, ctx, self.config, scene, t, life=self._life)
        self._native_cached = (key, canvas.image.copy())

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is not RenderProfile.MATRIX:
            self._native(canvas, paper_time(ctx))
            apply_burn_in_shift(canvas, ctx)
            return
        frame = int(ctx.now.timestamp() * self.config.fps)
        key = (frame, canvas.width, canvas.height)
        if self._cached is not None and self._cached[0] == key:
            canvas.image.paste(self._cached[1])
            return
        t = frame / self.config.fps
        self._draw(canvas, scene_at(self.config, t), t)
        if self.config.clock != "none":
            self._draw_clock(canvas, ctx)
        self._cached = (key, canvas.image.copy())

    def _draw(self, canvas: Canvas, scene: Scene, t: float) -> None:
        if scene == "starfield":
            starfield(canvas, t)
        elif scene == "plasma":
            plasma(canvas, t, self.config.palette)
        elif scene == "rain":
            rain(canvas, t)
        elif scene == "bounce":
            bounce(canvas, t, self.config.wordmark)
        elif scene == "life":
            draw_life(canvas, t, self._life)
        else:
            fireworks(canvas, t)

    def _draw_clock(self, canvas: Canvas, ctx: RenderContext) -> None:
        local = ctx.preferences.localize(ctx.now)
        if (self.config.hour_format or ctx.preferences.hour_format) == 24:  # noqa: PLR2004
            text = f"{local:%H:%M}"
        else:
            text = f"{local.hour % 12 or 12}:{local:%M}"
        center = self.config.clock == "center"
        wide = canvas.width >= 96  # noqa: PLR2004
        font = load_font(("10x20" if wide else "7x13B") if center else ("5x8" if wide else "4x6"))
        box = font.ink_box(text)
        if box is None:
            return
        pad = 2 if center else 1
        if center:
            x = (canvas.width - box.width) // 2
            y = (canvas.height - box.height) // 2
        else:
            x = canvas.width - box.width - pad - 1
            y = canvas.height - box.height - pad - 1
        canvas.rect(
            x - pad,
            y - pad,
            box.width + 2 * pad,
            box.height + 2 * pad,
            CLOCK_BACKING,
            filled=True,
        )
        if center:
            canvas.rect(
                x - pad - 1,
                y - pad - 1,
                box.width + 2 * pad + 2,
                box.height + 2 * pad + 2,
                scale(self.config.clock_color, 0.25),
            )
        canvas.text(x - box.left, y - box.top, text, font, self.config.clock_color)
