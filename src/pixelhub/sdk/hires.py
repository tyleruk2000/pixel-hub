"""Styles and type for high-resolution layouts (the ``eink`` and ``colour`` profiles).

A ``Style`` is the palette and the rules of one look, so one layout function can
draw both: black ink on white paper (crisp 1-bit, no greys unless the display
has them) or the dark instrument panel of the web UI (anti-aliased, restrained
signal colours). ``Metrics`` derives a type scale and spacing from the canvas
size, so layouts adapt to any display by measuring, never by model.

Text helpers wrap ``Canvas.scaled_text`` (IBM Plex Sans): ``y`` is always the
baseline, sizes are em sizes in pixels.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Literal

from pixelhub.render import RGB, Align, Canvas
from pixelhub.render.typeface import Weight, scalable_font
from pixelhub.sdk.profiles import RenderProfile

if TYPE_CHECKING:
    from pixelhub.sdk.context import RenderContext

Tone = Literal["text", "muted", "faint", "accent", "good", "caution", "alert", "sim"]
CAP_HEIGHT = 0.698
"""IBM Plex Sans cap height, as a fraction of the em size."""
ELLIPSIS = "…"
EINK_MIN_TEXT = 13
"""Smallest crisp size that stays legible on paper (semibold below 18 px)."""
EINK_REGULAR_MIN = 18
"""Below this size crisp regular strokes break up on paper: use semibold."""
COLOUR_MIN_TEXT = 10


@dataclass(frozen=True, slots=True)
class Style:
    """The palette and drawing rules of one look. Build with ``Style.eink``/``Style.colour``
    or ``style_for(ctx)``; read colours through ``tone`` so both looks share code."""

    eink: bool
    background: RGB
    panel: RGB
    """Card and panel fill (the paper itself on e-paper)."""
    border: RGB
    """Hairlines."""
    text: RGB
    muted: RGB
    faint: RGB
    accent: RGB
    good: RGB
    caution: RGB
    alert: RGB
    sim: RGB
    grey: bool = False
    """E-paper with grey levels: ``muted``/``faint`` are greys (use sparingly)."""

    @classmethod
    def paper(cls, *, grey: bool = False) -> Style:
        ink: RGB = (0, 0, 0)
        white: RGB = (255, 255, 255)
        return cls(
            eink=True,
            background=white,
            panel=white,
            border=ink,
            text=ink,
            muted=(85, 85, 85) if grey else ink,
            faint=(170, 170, 170) if grey else ink,
            accent=ink,
            good=ink,
            caution=ink,
            alert=ink,
            sim=ink,
            grey=grey,
        )

    @classmethod
    def colour(cls) -> Style:
        """The web UI's tokens: true black (AMOLED-safe), near-black panels, hairlines."""
        return cls(
            eink=False,
            background=(0, 0, 0),
            panel=(11, 13, 14),
            border=(38, 45, 48),
            text=(217, 221, 213),
            muted=(149, 158, 152),
            faint=(70, 78, 76),
            accent=(255, 176, 0),
            good=(95, 211, 138),
            caution=(255, 176, 0),
            alert=(255, 91, 58),
            sim=(184, 140, 255),
        )

    @property
    def crisp(self) -> bool:
        """1-bit glyphs and shapes (e-paper)."""
        return self.eink

    @property
    def ink(self) -> RGB:
        return self.text

    def tone(self, name: Tone) -> RGB:
        return {
            "text": self.text,
            "muted": self.muted,
            "faint": self.faint,
            "accent": self.accent,
            "good": self.good,
            "caution": self.caution,
            "alert": self.alert,
            "sim": self.sim,
        }[name]

    def signal(self, colour: RGB) -> RGB:
        """An app's own signal colour (airline swatch, flight category) or ink on paper."""
        return self.text if self.eink else colour


def style_for(ctx: RenderContext) -> Style:
    """The style for ``ctx.profile``; e-paper uses greys only if the display has them."""
    if ctx.profile is RenderProfile.EINK:
        caps = ctx.capabilities
        return Style.paper(grey=caps is not None and caps.colour == "gray")
    return Style.colour()


# -- metrics -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Metrics:
    """A type scale and spacing derived from the canvas area (no model checks)."""

    width: int
    height: int
    em: int
    """Body text size."""

    @classmethod
    def of(cls, width: int, height: int) -> Metrics:
        em = round(math.sqrt(width * height) / 28)
        return cls(width, height, max(11, min(44, em)))

    @property
    def tall(self) -> bool:
        return self.height > self.width * 1.2

    @property
    def wide(self) -> bool:
        """Much wider than tall (a strip such as 792x272)."""
        return self.width > self.height * 2.2

    @property
    def margin(self) -> int:
        return max(6, round(self.em * 0.9))

    @property
    def gap(self) -> int:
        return max(4, round(self.em * 0.6))

    @property
    def title(self) -> int:
        return round(self.em * 1.15)

    @property
    def label(self) -> int:
        return max(COLOUR_MIN_TEXT, round(self.em * 0.72))

    @property
    def small(self) -> int:
        return max(COLOUR_MIN_TEXT, round(self.em * 0.62))

    @property
    def hairline(self) -> int:
        return 1 if self.em < 28 else 2  # noqa: PLR2004

    def label_for(self, style: Style) -> int:
        """Label size, never below what stays crisp on paper."""
        return max(EINK_MIN_TEXT, self.label) if style.eink else self.label


# -- text ----------------------------------------------------------------------------------


def cap(size: int) -> int:
    """Cap height of ``size`` in pixels."""
    return round(size * CAP_HEIGHT)


def weight_for(style: Style, size: int, weight: Weight) -> Weight:
    """Crisp regular strokes break up when small: paper uses semibold below 18 px."""
    return "semibold" if style.eink and size < EINK_REGULAR_MIN else weight


def width_of(text: str, size: int, weight: Weight = "regular", tracking: float = 0.0) -> int:
    """Advance width of ``text``; ``tracking`` adds that fraction of the em per gap."""
    base = _width(text, size, weight)
    return base + round(tracking * size) * max(0, len(text) - 1)


@lru_cache(maxsize=4096)
def _width(text: str, size: int, weight: Weight) -> int:
    return round(scalable_font(size, weight).getlength(text))


def draw_text(
    canvas: Canvas,
    style: Style,
    x: int,
    y: int,
    text: str,
    *,
    size: int,
    color: RGB | None = None,
    weight: Weight = "regular",
    align: Align = Align.LEFT,
    tracking: float = 0.0,
) -> int:
    """One line at baseline ``y``; returns its width. ``tracking`` spaces letters (labels)."""
    if not text:
        return 0
    size = max(6, size)
    weight = weight_for(style, size, weight)
    ink = style.text if color is None else color
    if not tracking:
        return canvas.scaled_text(
            x, y, text, size, ink, weight=weight, align=align, crisp=style.crisp
        )
    total = width_of(text, size, weight, tracking)
    pen = x - (total // 2 if align is Align.CENTER else total if align is Align.RIGHT else 0)
    step = round(tracking * size)
    for ch in text:
        canvas.scaled_text(pen, y, ch, size, ink, weight=weight, crisp=style.crisp)
        pen += _width(ch, size, weight) + step
    return total


def draw_label(
    canvas: Canvas,
    style: Style,
    x: int,
    y: int,
    text: str,
    *,
    size: int,
    color: RGB | None = None,
    align: Align = Align.LEFT,
) -> int:
    """An upper-case, letter-spaced label (the web UI's technical labels)."""
    return draw_text(
        canvas,
        style,
        x,
        y,
        text.upper(),
        size=size,
        color=style.muted if color is None else color,
        weight="semibold",
        align=align,
        tracking=0.08,
    )


def fit_size(
    text: str,
    width: int,
    *,
    max_size: int,
    min_size: int = 6,
    weight: Weight = "regular",
    max_cap: int | None = None,
) -> int:
    """The largest size up to ``max_size`` at which ``text`` fits ``width`` (and whose
    cap height is at most ``max_cap``); ``min_size`` if nothing fits."""
    if max_cap is not None:
        max_size = min(max_size, int(max_cap / CAP_HEIGHT))
    if not text:
        return max(min_size, max_size)
    reference = _width(text, 100, weight)
    size = min(max_size, int(width * 100 / max(1, reference)))
    while size > min_size and _width(text, size, weight) > width:
        size -= 1
    return max(min_size, size)


def ellipsize(text: str, size: int, width: int, weight: Weight = "regular") -> str:
    """``text`` cut with an ellipsis so it fits ``width`` (unchanged if it fits)."""
    if _width(text, size, weight) <= width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _width(text[:mid].rstrip() + ELLIPSIS, size, weight) <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + ELLIPSIS if lo else ""


def draw_fitted(
    canvas: Canvas,
    style: Style,
    x: int,
    y: int,
    text: str,
    *,
    width: int,
    size: int,
    min_size: int | None = None,
    color: RGB | None = None,
    weight: Weight = "regular",
    align: Align = Align.LEFT,
) -> int:
    """Shrink ``text`` from ``size`` down to ``min_size`` to fit ``width``; then ellipsize.
    Returns the size used."""
    floor = min_size or (EINK_MIN_TEXT if style.eink else COLOUR_MIN_TEXT)
    used = fit_size(text, width, max_size=size, min_size=min(floor, size), weight=weight)
    shown = ellipsize(text, used, width, weight_for(style, used, weight))
    draw_text(canvas, style, x, y, shown, size=used, color=color, weight=weight, align=align)
    return used


def wrap(text: str, size: int, width: int, weight: Weight = "regular") -> list[str]:
    """Greedy word wrap to ``width`` pixels (a word longer than a line is ellipsized)."""
    lines: list[str] = []
    line = ""
    for word in text.split():
        candidate = f"{line} {word}".strip()
        if _width(candidate, size, weight) <= width:
            line = candidate
            continue
        if line:
            lines.append(line)
        line = word if _width(word, size, weight) <= width else ellipsize(word, size, width)
    if line:
        lines.append(line)
    return lines
