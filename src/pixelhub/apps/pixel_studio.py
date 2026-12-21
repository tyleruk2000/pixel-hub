"""Local pixel prints and variable-delay GIF playback, without labels on the artwork."""

from __future__ import annotations

import asyncio
import io
import math
from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

from PIL import Image, ImageDraw, ImageOps
from pydantic import BaseModel, ConfigDict, Field

from pixelhub.apps.native import PROFILES
from pixelhub.sdk import AppContext, AppManifest, AppPlugin, Canvas, RenderContext, RenderProfile

Style = Literal["original", "arcade", "amber", "handheld", "ice"]
PALETTES = {
    "arcade": ("#130f31", "#ee328b", "#77fffa"),
    "amber": ("#100a01", "#c15b07", "#fff1ae"),
    "handheld": ("#0d392b", "#648937", "#eaf7a1"),
    "ice": ("#050f21", "#2361aa", "#c0ffff"),
}
MAX_FRAMES, MAX_PIXELS = 160, 5_000_000
MAX_AREA = 1_000_000


class StudioConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset: str = Field(default="", pattern="^([a-f0-9]{24})?$")
    style: Style = "original"
    fit: Literal["fit", "fill"] = "fit"
    pixels: Literal[64, 128, 192, 320, 512] = Field(
        default=192, description="Pixel grid width before scaling to the display."
    )
    colours: Literal[4, 8, 16, 32, 64, 256] = 32
    speed: Literal[50, 100, 150, 200] = Field(default=100, description="Playback speed in percent.")
    still: int = Field(
        default=1,
        ge=1,
        le=MAX_FRAMES,
        description="E-paper holds this frame, or the final frame if shorter.",
    )


@dataclass(frozen=True)
class Clip:
    frames: list[Image.Image]
    ends: list[int]

    def index(self, ms: int) -> int:
        return bisect_right(self.ends, ms % self.ends[-1])


def decode(data: bytes) -> Clip:
    frames: list[Image.Image] = []
    ends: list[int] = []
    elapsed = pixels = 0
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "GIF")) as source:
            while True:
                pixels += source.width * source.height
                if (
                    source.width * source.height > MAX_AREA
                    or pixels > MAX_PIXELS
                    or len(frames) >= MAX_FRAMES
                ):
                    raise ValueError("Choose a smaller image or shorter animation.")
                rgba = ImageOps.exif_transpose(source.convert("RGBA"))
                rgb = Image.new("RGB", rgba.size)
                rgb.paste(rgba, mask=rgba.getchannel("A"))
                frames.append(rgb)
                elapsed += max(50, int(source.info.get("duration") or 100))
                ends.append(elapsed)
                try:
                    source.seek(len(frames))
                except EOFError:
                    break
    except (
        OSError,
        Image.DecompressionBombError,
        SyntaxError,
        TypeError,
        OverflowError,
        IndexError,
    ) as exc:
        raise ValueError("Choose a valid PNG, JPEG or GIF.") from exc
    return Clip(frames, ends)


def poster(
    frame: Image.Image, c: StudioConfig, size: tuple[int, int], *, paper: bool
) -> Image.Image:
    w, h = size
    ratio = min(1, c.pixels / max(w, h))
    grid = max(1, round(w * ratio)), max(1, round(h * ratio))
    scale = ImageOps.fit if c.fit == "fill" else ImageOps.pad
    art = scale(frame, grid, method=Image.Resampling.BOX)
    art = art.quantize(c.colours).convert("RGB")
    if paper:
        art = art.convert("1").convert("RGB")
    elif c.style != "original":
        dark, mid, bright = PALETTES[c.style]
        art = ImageOps.colorize(art.convert("L"), dark, bright, mid)
    return art.resize(size, Image.Resampling.NEAREST)


@lru_cache(maxsize=48)
def crystal(tick: int) -> Image.Image:
    """A phosphor wireframe octahedron floating above a perspective grid."""
    img = Image.new("RGB", (160, 90), (7, 6, 26))
    d = ImageDraw.Draw(img)
    for y in range(58):
        d.line((0, y, 159, y), fill=(12 + y, 8 + y // 5, 38 + y))
    for i in range(72):
        d.point((i * 73 % 160, i * i * 13 % 55), fill=(120 + i, 124 + i, 255))
    for x in range(-200, 401, 20):
        d.line((80, 51, x, 91), fill="#5f268c")
    for i in range(7):
        y = 57 + round(((i + tick % 12 / 12) / 7) ** 2 * 36)
        d.line((0, y, 160, y), fill="#8457fe")
    a = tick * math.pi / 24
    cy = 39 + round(3 * math.cos(a))
    d.ellipse((56, 72, 104, 77), fill="#180f32", outline="#ff4ea7")
    ring = [
        (
            80 + round(28 * math.cos(a + i * math.pi / 2)),
            cy + round(9 * math.sin(a + i * math.pi / 2)),
        )
        for i in range(4)
    ]
    for i in range(4):
        left, right = ring[i], ring[(i + 1) % 4]
        if left[0] > right[0]:
            d.polygon(
                (left, right, (80, cy - 30)), fill=("#8049fd", "#1192cb")[i % 2], outline="#8bfff1"
            )
            d.polygon(
                (left, right, (80, cy + 28)), fill=("#3b2380", "#82298c")[i % 2], outline="#ff8be7"
            )
    return img


class PixelStudioApp(AppPlugin[StudioConfig]):
    Config = StudioConfig
    manifest = AppManifest(
        id="pixel_studio",
        name="Pixel studio",
        version="1.0.0",
        author="PixelHub",
        description="Loop a GIF or turn a photo into a pixel print. No overlays.",
        min_width=64,
        min_height=32,
        profiles=PROFILES,
        frame_interval=0.05,
        icon_art=("..###..", ".#...#.", "#######", ".#.#.#.", "..#.#..", "...#...", "......."),
    )

    def __init__(self, config: StudioConfig) -> None:
        super().__init__(config)
        self.clip: Clip | None = None
        self.available: Callable[[], bool] = lambda: True
        self.last: tuple[tuple[int, int, int, bool], Image.Image] | None = None

    async def start(self, ctx: AppContext) -> None:
        key = self.config.asset
        if key and ctx.media is not None:
            data = ctx.media(key)
            if data:
                self.clip = await asyncio.to_thread(decode, data)
                lookup = ctx.media
                self.available = lambda: lookup(key) is not None

    async def stop(self) -> None:
        self.clip = self.last = None
        self.available = lambda: True

    def state(self) -> dict[str, Any]:
        return {
            "frames": len(self.clip.frames) if self.clip else 0,
            "style": self.config.style,
            "source": "crystal"
            if not self.config.asset
            else "library"
            if self.clip and self.available()
            else "unavailable",
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        c = self.config
        paper = ctx.profile == RenderProfile.EINK
        ms = int(ctx.now.timestamp() * 10 * c.speed)
        if not c.asset:
            index = min(c.still, 48) - 1 if paper else ms // 100 % 48
            frame = crystal(index)
        elif self.clip and self.available():
            index = min(c.still, len(self.clip.frames)) - 1 if paper else self.clip.index(ms)
            frame = self.clip.frames[index]
        else:
            canvas.image.paste("white" if paper else "black", (0, 0, canvas.width, canvas.height))
            d = ImageDraw.Draw(canvas.image)
            for i in (4, 9):
                d.line(
                    (
                        canvas.width // 2 - 7 + i,
                        canvas.height // 2,
                        canvas.width // 2 - 5 + i,
                        canvas.height // 2,
                    ),
                    fill="black" if paper else "white",
                )
            return
        key = (index, canvas.width, canvas.height, paper)
        if not self.last or self.last[0] != key:
            self.last = key, poster(frame, c, canvas.image.size, paper=paper)
        canvas.image.paste(self.last[1])
