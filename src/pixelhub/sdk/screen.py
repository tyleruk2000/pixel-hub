"""The shared screen frame from docs/design-language.md, implemented once.

``draw_frame`` draws the header (title left, context right), the 1-px status
rule, the dim footer rule and the footer line, and returns the body rectangle.
It also shows data freshness the same way on every screen:

* stale data: the status rule turns dim grey and the footer reads ``DATA 14M OLD``;
* simulated data: a ``SIM`` tag at the right of the footer;
* no data yet or a failed first fetch: the rule is grey; draw the body with
  ``draw_data_notice`` (never invent values: show ``--``).

Below 48 px of height the footer is dropped and the markers move into the
header; below 24 px there is no frame at all and a corner pixel carries them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pixelhub.render import RGB, Align, Bitmap, BitmapFont, Canvas, load_font
from pixelhub.sdk.data import DataState, Freshness, format_age

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.sdk.context import RenderContext

# -- semantic colours (design language: colour carries meaning) ---------------------------

TEXT: RGB = (220, 220, 220)
"""Primary text."""
LABEL: RGB = (120, 120, 120)
"""Dim labels and secondary text."""
FAINT: RGB = (55, 55, 55)
"""Tracks, ticks and placeholders."""
BAND: RGB = (18, 18, 22)
"""Alternate table row background."""
RULE_DIM: RGB = (40, 40, 40)
"""The footer rule."""
ACCENT: RGB = (60, 130, 220)
"""The neutral status rule."""
GOOD: RGB = (40, 205, 90)
CAUTION: RGB = (255, 176, 0)
ALERT: RGB = (235, 45, 45)
STALE: RGB = (75, 75, 75)
"""Status rule while data is stale or missing."""
SIM: RGB = (170, 90, 255)
"""The SIM tag: simulated data."""

FULL_FRAME_MIN_HEIGHT = 48
"""From this height the frame has a footer."""
COMPACT_FRAME_MIN_HEIGHT = 24
"""From this height (and below the full frame) the frame has a header only."""
HEADER_FONT = "4x6"
WIDE_MARGIN_MIN_WIDTH = 96


@dataclass(frozen=True, slots=True)
class Rect:
    """A pixel rectangle; ``right`` and ``bottom`` are exclusive."""

    x: int
    y: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def bottom(self) -> int:
        return self.y + self.height

    def inset(self, dx: int, dy: int = 0) -> Rect:
        return Rect(
            self.x + dx, self.y + dy, max(0, self.width - 2 * dx), max(0, self.height - 2 * dy)
        )

    def rows(self, count: int, gap: int = 0) -> list[Rect]:
        """Split into ``count`` equal rows (any remainder goes to the last)."""
        height = (self.height - gap * (count - 1)) // count
        rows = [Rect(self.x, self.y + i * (height + gap), self.width, height) for i in range(count)]
        last = rows[-1]
        rows[-1] = Rect(last.x, last.y, last.width, self.bottom - last.y)
        return rows

    def columns(self, widths: Sequence[int], gap: int = 0) -> list[Rect]:
        """Split into columns of the given widths; a width of 0 takes the rest."""
        fixed = sum(widths) + gap * (len(widths) - 1)
        flexible = max(0, self.width - fixed)
        out: list[Rect] = []
        x = self.x
        for w in widths:
            width = w or flexible
            out.append(Rect(x, self.y, width, self.height))
            x += width + gap
        return out


@dataclass(frozen=True, slots=True)
class FrameLayout:
    """Where the parts of the frame go at one canvas size."""

    header: Rect | None
    rule_y: int | None
    body: Rect
    footer_rule_y: int | None
    footer: Rect | None

    @property
    def compact(self) -> bool:
        """True when there is no footer (secondary rows should be dropped too)."""
        return self.footer is None


def frame_layout(width: int, height: int) -> FrameLayout:
    margin = 2 if width >= WIDE_MARGIN_MIN_WIDTH else 1
    if height >= FULL_FRAME_MIN_HEIGHT:
        return FrameLayout(
            header=Rect(margin, 1, width - 2 * margin, 6),
            rule_y=7,
            body=Rect(margin, 9, width - 2 * margin, height - 18),
            footer_rule_y=height - 8,
            footer=Rect(margin, height - 6, width - 2 * margin, 6),
        )
    if height >= COMPACT_FRAME_MIN_HEIGHT:
        return FrameLayout(
            header=Rect(margin, 0, width - 2 * margin, 6),
            rule_y=6,
            body=Rect(margin, 8, width - 2 * margin, height - 8),
            footer_rule_y=None,
            footer=None,
        )
    return FrameLayout(None, None, Rect(0, 0, width, height), None, None)


def fit_text(text: str, font: BitmapFont, width: int) -> str:
    """``text`` cut (from the end) to fit ``width`` pixels."""
    while text and font.text_width(text) > width:
        text = text[:-1]
    return text.rstrip()


def largest_font(text: str, width: int, names: Sequence[str]) -> BitmapFont:
    """The first font in ``names`` that fits ``text`` into ``width`` (else the last)."""
    for name in names:
        font = load_font(name)
        if font.text_width(text) <= width:
            return font
    return load_font(names[-1])


def draw_tag(canvas: Canvas, right: int, y: int, text: str, color: RGB) -> int:
    """A filled tag (black text on ``color``) ending at ``right``; returns its left edge."""
    font = load_font(HEADER_FONT)
    width = font.text_width(text) + 1
    left = right - width - 1
    canvas.rect(left, y - 1, width + 1, 7, color, filled=True)
    canvas.text(left + 1, y, text, font, (0, 0, 0))
    return left


def draw_ticker(
    canvas: Canvas,
    rect: Rect,
    text: str,
    font: BitmapFont,
    color: RGB,
    *,
    now: datetime,
    speed: float = 15.0,
    gap: int = 24,
) -> None:
    """One line of text in ``rect``; scrolls right-to-left at ``speed`` px/s if it does
    not fit. The position is computed from ``now``, so frames are deterministic; the
    app's ``frame_interval`` sets how smooth it looks (0.1 s is a good start)."""
    if rect.width <= 0 or rect.height <= 0 or not text:
        return
    text_width = font.text_width(text)
    if text_width <= rect.width:
        canvas.text(rect.x, rect.y, text, font, color)
        return
    period = text_width + gap
    offset = int(now.timestamp() * speed) % period
    strip = Canvas(rect.width, rect.height)
    strip.image.paste(canvas.image.crop((rect.x, rect.y, rect.right, rect.bottom)))
    strip.text(-offset, 0, text, font, color)
    strip.text(-offset + period, 0, text, font, color)
    canvas.image.paste(strip.image, (rect.x, rect.y))


def draw_frame(
    canvas: Canvas,
    ctx: RenderContext,
    *,
    title: str,
    context: str = "",
    rule: RGB = ACCENT,
    footer: str = "",
    footer_color: RGB = LABEL,
    data: Freshness | None = None,
    title_color: RGB = TEXT,
    context_color: RGB = LABEL,
) -> Rect:
    """Draw the shared frame and return the body rectangle to draw into.

    ``rule`` is the status colour (``ACCENT``, ``GOOD``, ``CAUTION``, ``ALERT`` or
    any app-defined colour); it turns ``STALE`` grey while ``data`` is stale or
    missing. ``footer`` scrolls if it is too long. Pass ``data`` (see
    ``Freshness.of``) to get the stale marker and the SIM tag for free.
    """
    layout = frame_layout(canvas.width, canvas.height)
    font = load_font(HEADER_FONT)
    state = data.state if data is not None else DataState.OK
    simulated = data is not None and data.simulated
    stale_text = (
        format_age(data.age)
        if data is not None and state is DataState.STALE and data.age is not None
        else None
    )
    rule_color = rule if state is DataState.OK else STALE

    if layout.header is None:  # tiny: no frame, a corner pixel carries the state
        marker = SIM if simulated else (STALE if state is not DataState.OK else None)
        if marker is not None:
            canvas.pixel(canvas.width - 1, 0, marker)
        return layout.body

    header = layout.header
    right = header.right
    if layout.compact and simulated:
        right = draw_tag(canvas, header.right, header.y + 1, "SIM", SIM) - 2
    elif layout.compact and stale_text is not None:
        old = f"{stale_text} OLD"
        canvas.text(header.right, header.y, old, font, CAUTION, align=Align.RIGHT)
        right -= font.text_width(old) + 3
    elif context:
        title_width = font.text_width(title)
        shown = fit_text(context, font, header.right - header.x - title_width - 4)
        canvas.text(header.right, header.y, shown, font, context_color, align=Align.RIGHT)
        right -= font.text_width(shown) + 4
    canvas.text(header.x, header.y, fit_text(title, font, right - header.x), font, title_color)
    if layout.rule_y is not None:
        canvas.hline(0, layout.rule_y, canvas.width, rule_color)

    if layout.footer is not None and layout.footer_rule_y is not None:
        canvas.hline(0, layout.footer_rule_y, canvas.width, RULE_DIM)
        area = layout.footer
        if simulated:
            left = draw_tag(canvas, area.right, area.y, "SIM", SIM)
            area = Rect(area.x, area.y, left - 3 - area.x, area.height)
        if stale_text is not None:
            draw_ticker(canvas, area, f"DATA {stale_text} OLD", font, CAUTION, now=ctx.now)
        else:
            draw_ticker(canvas, area, footer, font, footer_color, now=ctx.now)
    return layout.body


def draw_notice(
    canvas: Canvas,
    rect: Rect,
    message: str,
    detail: Sequence[str] = (),
    *,
    color: RGB = TEXT,
    detail_color: RGB = LABEL,
) -> None:
    """A short centred message for empty states (``SET LOCATION``, ``NO DATA``)."""
    big = largest_font(message, rect.width, ("6x10", "5x8", "4x6"))
    small = load_font("4x6")
    max_lines = max(0, (rect.height - big.line_height - 2) // (small.line_height + 1))
    lines = [fit_text(d, small, rect.width) for d in detail][:max_lines]
    height = big.line_height + sum(small.line_height + 1 for _ in lines) + (2 if lines else 0)
    y = rect.y + (rect.height - height) // 2
    cx = rect.x + rect.width // 2
    canvas.text(cx, y, fit_text(message, big, rect.width), big, color, align=Align.CENTER)
    y += big.line_height + 2
    for line in lines:
        canvas.text(cx, y, line, small, detail_color, align=Align.CENTER)
        y += small.line_height + 1


_BEACON = Bitmap.from_rows(
    [
        "..#.......#..",
        ".#..#...#..#.",
        "#..#.....#..#",
        "#.#...#...#.#",
        "#.#..###..#.#",
        "#.#...#...#.#",
        "#..#..#..#..#",
        ".#..#.#.#..#.",
        "..#..#.#..#..",
        ".....#.#.....",
        "....#...#....",
        "....#####....",
        "...#.....#...",
    ]
)
_WARNING = Bitmap.from_rows(
    [
        "......#......",
        ".....#.#.....",
        ".....#.#.....",
        "....#...#....",
        "....#.#.#....",
        "...#..#..#...",
        "...#..#..#...",
        "..#...#...#..",
        "..#...#...#..",
        ".#.........#.",
        ".#....#....#.",
        "#...........#",
        "#############",
    ]
)


def draw_data_notice(canvas: Canvas, rect: Rect, data: Freshness) -> bool:
    """If there is no data, say why in ``rect`` and return True; else draw nothing."""
    if data.has_data:
        return False
    failed = data.state is DataState.ERROR
    icon = _WARNING if failed else _BEACON
    # Reserve enough room for both lines at the smallest grid size.
    scale = min(2, rect.height // (icon.height + 4), rect.width // 60)
    if scale:
        side = icon.width * scale
        gap = 3 * scale
        y = rect.y + (rect.height - side) // 2
        canvas.blit(icon, rect.x + scale, y, CAUTION if failed else ACCENT, scale)
        offset = side + gap
        rect = Rect(rect.x + offset, rect.y, rect.width - offset, rect.height)
    if failed:
        title = data.failure_label.upper()
        if load_font("4x6").text_width(title) > rect.width:
            title = "NO DATA"
        draw_notice(canvas, rect, title, ["RETRYING"], color=CAUTION)
    else:
        draw_notice(canvas, rect, "WAITING", ["FOR DATA"])
    return True
