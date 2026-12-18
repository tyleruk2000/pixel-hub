"""Message board: up to four pages of text, set as large as fits, with optional borders.

A ``|`` in a page starts a new line. ``auto`` size picks the largest bundled font
(and integer scale) that fits every line; lines that do not fit even the smallest
font scroll sideways if scrolling is on (else they are set small and clipped).
Characters the font lacks become an accent-free equivalent where one exists (``é`` to
``e``) and otherwise the visible replacement glyph, so a typo never renders blank.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pixelhub.apps.native import PROFILES, RotatingPage, lettering, paper_time
from pixelhub.render.color import AMBER, scale
from pixelhub.sdk import (
    RGB,
    Align,
    AppCategory,
    AppManifest,
    BitmapFont,
    Canvas,
    ColorValue,
    Rect,
    RenderContext,
    RenderProfile,
    load_font,
)
from pixelhub.sdk.hires import Metrics, style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page
from pixelhub.sdk.widgets import page_index

MAX_PAGES = 4
LINE_BREAK = "|"
FALLBACK = "�"
STYLES: tuple[tuple[str, int], ...] = (
    ("10x20", 3),
    ("10x20", 2),
    ("9x18B", 2),
    ("7x13B", 2),
    ("6x10", 2),
    ("10x20", 1),
    ("9x18B", 1),
    ("7x13B", 1),
    ("6x10", 1),
    ("5x8", 1),
    ("4x6", 1),
    ("tom-thumb", 1),
)
"""(font, scale) candidates, largest first."""
SIZE_CAPS = {"auto": 0, "large": 5, "medium": 6, "small": 9}
"""Index into STYLES of the largest style each size allows."""
SCROLL_GAP = 0.5
"""Gap between repeats of a scrolling line, as a fraction of the visible width."""
BORDER_DIM = 0.35

Border = Literal["none", "line", "double", "dots", "corners"]
BORDER_INSET: dict[Border, int] = {"none": 1, "line": 3, "double": 5, "dots": 3, "corners": 3}


class MessageConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_1: str = Field(
        default="WELCOME|HOME", max_length=200, description="Text; '|' starts a new line"
    )
    page_2: str = Field(default="", max_length=200, description="Empty: page not used")
    page_3: str = Field(default="", max_length=200, description="Empty: page not used")
    page_4: str = Field(default="", max_length=200, description="Empty: page not used")
    size: Literal["auto", "large", "medium", "small"] = Field(
        default="auto", description="auto: as large as fits"
    )
    align: Literal["left", "center", "right"] = "center"
    color: ColorValue = AMBER
    border: Border = "none"
    border_color: ColorValue | None = Field(
        default=None, description="Defaults to a dimmed version of 'color'"
    )
    scroll: bool = Field(default=True, description="Scroll lines too long to fit")
    scroll_speed: int = Field(default=20, ge=5, le=60, description="Pixels per second")
    page_seconds: int = Field(default=8, ge=2, le=600, description="Seconds per page")

    @model_validator(mode="after")
    def _has_text(self) -> MessageConfig:
        if not self.pages():
            raise ValueError("write a message on at least one page")
        return self

    def pages(self) -> list[list[str]]:
        found = []
        for n in range(1, MAX_PAGES + 1):
            text: str = getattr(self, f"page_{n}")
            lines = [line.strip() for line in text.split(LINE_BREAK)]
            if any(lines):
                found.append(lines)
        return found


def sanitise(text: str, font: BitmapFont) -> str:
    """``text`` with every character the font can draw (see the module docstring)."""
    out = []
    for ch in text:
        if ch in font:
            out.append(ch)
            continue
        if not ch.isprintable():
            continue
        base = unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode()
        out.append(base if base and all(c in font for c in base) else FALLBACK)
    return "".join(out)


@dataclass(frozen=True, slots=True)
class Fit:
    font: BitmapFont
    scale: int
    lines: list[str]
    scrolls: bool


def fit(lines: list[str], area: Rect, size: str, *, scroll: bool) -> Fit:
    """The largest style (within ``size``) for ``lines`` in ``area``."""
    styles = STYLES[SIZE_CAPS[size] :]
    tallest_fitting: Fit | None = None
    for name, sc in styles:
        font = load_font(name)
        shown = [sanitise(line, font) for line in lines]
        if _block_height(font, sc, len(shown)) > area.height:
            continue
        if tallest_fitting is None and sc == 1:  # scrolling text reads best unscaled
            tallest_fitting = Fit(font, sc, shown, scrolls=True)
        if max(font.text_width(line, sc) for line in shown) <= area.width:
            return Fit(font, sc, shown, scrolls=False)
    if scroll and tallest_fitting is not None:
        return tallest_fitting
    font = load_font(styles[-1][0])
    return Fit(font, 1, [sanitise(line, font) for line in lines], scrolls=False)


def _pitch(font: BitmapFont, sc: int) -> int:
    return font.line_height * sc + sc


def _block_height(font: BitmapFont, sc: int, count: int) -> int:
    """Ink height of ``count`` lines of capitals and digits."""
    cap = font.ink_box("HMW0", sc)
    cap_height = cap.height if cap else font.line_height * sc
    return (count - 1) * _pitch(font, sc) + cap_height


class MessageApp(RotatingPage[MessageConfig]):
    manifest = AppManifest(
        profiles=PROFILES,
        id="message",
        name="Message board",
        description="Your own messages, as large as they fit, with borders and scrolling.",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.UTILITIES,
        icon_art=("#######", "#.....#", "#.###.#", "#.....#", "#.##..#", "#.....#", "#######"),
        min_width=32,
        min_height=16,
        frame_interval=0.05,
    )
    Config = MessageConfig

    def state(self) -> dict[str, Any]:
        return {"pages": self.config.pages()}

    def _native(self, canvas: Canvas, ctx: RenderContext) -> None:
        pages = self.config.pages()
        index = self.page(ctx, self.config.page_seconds, len(pages))
        style = style_for(ctx)
        m = Metrics.of(canvas.width, canvas.height)
        if style.eink:
            body = draw_page(
                canvas,
                ctx,
                style,
                title="Message",
                context=f"{index + 1} / {len(pages)}" if len(pages) > 1 else "",
            )
        else:
            canvas.fill(style.background)
            body = Rect(0, 0, canvas.width, canvas.height).inset(m.margin, m.margin)
        ink = style.signal(self.config.color)
        _draw_border(
            canvas,
            self.config.border,
            style.signal(self.config.border_color or scale(ink, BORDER_DIM)),
        )
        limit = {"auto": body.height, "large": 6 * m.em, "medium": 4 * m.em, "small": 2 * m.em}
        lettering(
            canvas,
            style,
            body,
            pages[index],
            limit=limit[self.config.size],
            align=Align(self.config.align),
            color=ink,
        )

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is not RenderProfile.MATRIX:
            self._native(canvas, paper_time(ctx))
            apply_burn_in_shift(canvas, ctx)
            return
        pages = self.config.pages()
        lines = pages[page_index(ctx.now, self.config.page_seconds, len(pages))]
        color = self.config.color
        border = self.config.border
        _draw_border(canvas, border, self.config.border_color or scale(color, BORDER_DIM))
        inset = BORDER_INSET[border] + (1 if canvas.width >= 96 else 0)  # noqa: PLR2004
        area = Rect(0, 0, canvas.width, canvas.height).inset(inset, inset)
        style = fit(lines, area, self.config.size, scroll=self.config.scroll)
        self._draw_lines(canvas, area, style, color, ctx.now)

    def _draw_lines(
        self, canvas: Canvas, area: Rect, style: Fit, color: RGB, now: datetime
    ) -> None:
        font, sc = style.font, style.scale
        cap = font.ink_box("HMW0", sc)
        cap_top = cap.top if cap else 0
        top = area.y + (area.height - _block_height(font, sc, len(style.lines))) // 2 - cap_top
        for i, line in enumerate(style.lines):
            y = top + i * _pitch(font, sc)
            width = font.text_width(line, sc)
            if width > area.width and style.scrolls:
                self._scroll(canvas, area, line, y=y, style=style, color=color, now=now)
                continue
            x = {
                "left": area.x,
                "center": area.x + (area.width - width) // 2,
                "right": area.right - width,
            }[self.config.align]
            canvas.text(max(area.x, x), y, line, font, color, scale=sc)

    def _scroll(
        self,
        canvas: Canvas,
        area: Rect,
        line: str,
        *,
        y: int,
        style: Fit,
        color: RGB,
        now: datetime,
    ) -> None:
        """One line scrolling right to left inside ``area`` (deterministic from ``now``)."""
        font, sc = style.font, style.scale
        period = font.text_width(line, sc) + int(area.width * SCROLL_GAP)
        offset = int(now.timestamp() * self.config.scroll_speed) % period
        height = font.line_height * sc
        strip = Canvas(area.width, height)
        strip.image.paste(canvas.image.crop((area.x, y, area.right, y + height)))
        strip.text(-offset, 0, line, font, color, scale=sc)
        strip.text(period - offset, 0, line, font, color, scale=sc)
        canvas.image.paste(strip.image.crop((0, 0, area.width, height)), (area.x, y))


def _draw_border(canvas: Canvas, border: Border, color: RGB) -> None:
    w, h = canvas.width, canvas.height
    if border in {"line", "double"}:
        canvas.rect(0, 0, w, h, color)
    if border == "double":
        canvas.rect(2, 2, w - 4, h - 4, color)
    elif border == "dots":
        for x in range(0, w, 2):
            canvas.pixel(x, 0, color)
            canvas.pixel(x, h - 1, color)
        for y in range(0, h, 2):
            canvas.pixel(0, y, color)
            canvas.pixel(w - 1, y, color)
    elif border == "corners":
        arm = max(3, min(w, h) // 6)
        for x, y in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
            canvas.hline(min(x, w - arm), y, arm, color)
            canvas.vline(x, min(y, h - arm), arm, color)
