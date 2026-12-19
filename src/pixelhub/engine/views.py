"""Rendering for a display that is not the main matrix: render profiles and the fallback.

A ``DisplayView`` says how a display wants frames: its upright size, its render
profile and how its pixels show light. An app with a native layout for the
profile renders at that size directly. Otherwise its matrix layout is rendered
at ``size // k`` (the largest integer ``k`` that keeps a comfortable matrix
canvas), scaled up by ``k`` with nearest-neighbour and centred.

Matrix art is lit pixels on black. For displays that are not RGB the scaled
frame is converted so it stays readable: on e-paper every lit pixel becomes
black ink on a white page ("paper"); on monochrome or grey emissive screens lit
pixels stay lit, however dim ("lit"). Native e-paper layouts draw ink on
paper themselves and are left alone.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Literal

from PIL import Image, ImageChops, ImageOps

from pixelhub.engine.frame import Frame
from pixelhub.render.themes import PanelTheme
from pixelhub.sdk import RenderProfile

if TYPE_CHECKING:
    from pixelhub.engine.frame import FrameSink
    from pixelhub.sdk import DisplayCapabilities

Tone = Literal["colour", "gray", "mono"]
"""How the display shows light: full colour, grey levels, or on/off."""

COMFORTABLE = (128, 64)
"""The matrix canvas apps are designed for."""
LIT = 24
"""Grey level (0-255) above which a matrix pixel counts as lit: dim LED art survives."""
INK_GAIN = 2
"""Grey displays: how much darker than its brightness a lit pixel's ink is drawn."""
BAYER_4X4 = (0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5)


@dataclass(frozen=True, slots=True)
class DisplayView:
    width: int
    """Upright (logical) size."""
    height: int
    profile: RenderProfile
    tone: Tone = "colour"
    paper: bool = False
    """Reflective display (e-paper): matrix art is drawn as ink on a white page."""
    dither: bool = False
    """Ordered dithering instead of a threshold where mono displays convert matrix art."""
    capabilities: DisplayCapabilities | None = None
    theme: PanelTheme | None = None


@dataclass(frozen=True, slots=True)
class RenderPlan:
    """What the engine renders for a view: a session size and profile, and a conversion."""

    width: int
    height: int
    profile: RenderProfile
    scale: int
    """Nearest-neighbour factor from the session's frames to the view."""
    convert: bool
    """Frames are scaled, centred and toned for the view (else passed through)."""


def fallback_canvas(
    width: int, height: int, min_width: int, min_height: int
) -> tuple[int, int, int]:
    """``(w, h, k)``: render at ``w x h`` = ``size // k`` and scale up by ``k``.

    ``k`` is the largest factor that keeps the canvas at least 128x64 (the size
    matrix layouts are designed for, also on portrait displays: narrower canvases
    crowd them) and at least the app's minimum; 1 if the display is smaller.
    """
    floor_w, floor_h = max(COMFORTABLE[0], min_width), max(COMFORTABLE[1], min_height)
    k = max(1, min(width // floor_w, height // floor_h))
    return width // k, height // k, k


def plan_view(
    view: DisplayView, profiles: tuple[RenderProfile, ...], min_size: tuple[int, int]
) -> RenderPlan:
    """Native layout when the app has one for the view's profile, else the matrix fallback."""
    if view.profile is not RenderProfile.MATRIX and view.profile in profiles:
        return RenderPlan(view.width, view.height, view.profile, 1, convert=False)
    if view.profile is RenderProfile.MATRIX:
        width, height, k = view.width, view.height, 1
    else:
        width, height, k = fallback_canvas(view.width, view.height, *min_size)
    convert = k > 1 or view.tone != "colour" or view.paper
    return RenderPlan(width, height, RenderProfile.MATRIX, k, convert=convert)


class ConvertingSink:
    """Scales, centres and tones a session's matrix frames for one view."""

    def __init__(self, inner: FrameSink, view: DisplayView, scale: int) -> None:
        self.inner = inner
        self._view = view
        self._scale = scale

    def submit(self, frame: Frame) -> None:
        image = convert_matrix_image(frame.to_image(), self._view, self._scale)
        self.inner.submit(
            Frame(
                frame.app_id,
                image.width,
                image.height,
                image.tobytes(),
                frame.rendered_at,
                frame.error,
            )
        )

    def close(self) -> None:
        self.inner.close()


def convert_matrix_image(image: Image.Image, view: DisplayView, scale: int) -> Image.Image:
    """A matrix frame scaled by ``scale``, centred on ``view``'s size, in its tone."""
    if scale > 1:
        image = image.resize((image.width * scale, image.height * scale), Image.Resampling.NEAREST)
    if image.size != (view.width, view.height):
        page = Image.new("RGB", (view.width, view.height))
        page.paste(image, ((view.width - image.width) // 2, (view.height - image.height) // 2))
        image = page
    if view.tone == "colour" and not view.paper:
        return image
    grey = image.convert("L")
    if view.tone == "mono":
        lit = _dither(grey) if view.dither else grey.point(lambda v: 255 if v >= LIT else 0)
    elif view.tone == "gray":
        lit = grey.point(lambda v: min(255, v * INK_GAIN))
    else:
        lit = grey
    return (ImageOps.invert(lit) if view.paper else lit).convert("RGB")


def _dither(grey: Image.Image) -> Image.Image:
    """Ordered (4x4 Bayer) dithering: grey levels become a stable on/off pattern."""
    boosted = grey.point(lambda v: min(255, v * INK_GAIN))
    above = ImageChops.subtract(boosted, _threshold_map(grey.width, grey.height))
    return above.point(lambda v: 255 if v > 0 else 0)


@lru_cache(maxsize=8)
def _threshold_map(width: int, height: int) -> Image.Image:
    tile = Image.new("L", (4, 4))
    tile.putdata([v * 16 + 8 for v in BAYER_4X4])
    row = Image.new("L", (width, 4))
    for x in range(0, width, 4):
        row.paste(tile, (x, 0))
    full = Image.new("L", (width, height))
    for y in range(0, height, 4):
        full.paste(row, (0, y))
    return full
