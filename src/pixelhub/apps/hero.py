"""The hero-value pattern from docs/design-language.md: large digits, small dim labels beneath.

Used by the countdown (``DD HH MM SS``) and the timers (``MM SS``). Digits are laid
out on a fixed cell so a ticking value never jitters, and the largest bundled font
(with integer scaling) that fits the rectangle is chosen.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from pixelhub.sdk import RGB, Align, BitmapFont, Canvas, Rect, load_font

HERO_STYLES: tuple[tuple[str, int], ...] = (
    ("10x20", 2),
    ("9x18B", 2),
    ("7x13B", 2),
    ("10x20", 1),
    ("9x18B", 1),
    ("7x13B", 1),
    ("6x10", 1),
    ("5x8", 1),
    ("tom-thumb", 1),
)
"""Candidate (font, scale) pairs, largest first."""
DIGITS = "0123456789"
LABEL_GAP = 3
"""Pixels between the digits' ink and the labels."""


@dataclass(frozen=True, slots=True)
class Group:
    """One block of digits (``"05"``) and the dim label under it (``"HRS"``)."""

    value: str
    label: str


@dataclass(frozen=True, slots=True)
class _Metrics:
    font: BitmapFont
    scale: int
    cell: int
    """Pen advance per character."""
    lead: int
    """Left bearing of the digit ink inside a cell."""
    ink_width: int
    """Width of one digit's ink."""
    top: int
    """Top of the digit ink below the line-box top."""
    height: int
    gap: int
    """Pixels between groups."""

    @classmethod
    def of(cls, name: str, scale: int) -> _Metrics:
        font = load_font(name)
        box = font.ink_box(DIGITS, scale)
        if box is None:
            raise ValueError(f"font {name} has no digits")
        glyphs = [font.glyph(d) for d in DIGITS]
        lead = min(g.x_offset for g in glyphs) * scale
        right = max(g.x_offset + g.width for g in glyphs) * scale
        cell = font.glyph("0").advance * scale
        return cls(
            font, scale, cell, lead, right - lead, box.top, box.height, max(4, cell * 2 // 3)
        )

    def group_width(self, text: str) -> int:
        return (len(text) - 1) * self.cell + self.ink_width if text else 0

    def width(self, groups: Sequence[Group]) -> int:
        widths = [self.group_width(g.value) for g in groups]
        return sum(widths) + self.gap * (len(widths) - 1)


def hero_metrics(
    groups: Sequence[Group], width: int, height: int, *, labels: bool = True
) -> _Metrics:
    """The largest style whose digits (and labels) fit ``width`` x ``height``."""
    label_height = load_font("tom-thumb").line_height - 1 + LABEL_GAP if labels else 0
    candidates = [_Metrics.of(name, sc) for name, sc in HERO_STYLES]
    for metrics in candidates:
        if metrics.width(groups) <= width and metrics.height + label_height <= height:
            return metrics
    return candidates[-1]


def draw_hero(
    canvas: Canvas,
    rect: Rect,
    groups: Sequence[Group],
    color: RGB,
    label_color: RGB,
    *,
    labels: bool = True,
    max_height: int | None = None,
) -> Rect:
    """Draw ``groups`` centred in ``rect``; returns the ink rectangle used.

    ``max_height`` caps the digit block (to leave room for rows below it).
    """
    limit = rect.height if max_height is None else min(rect.height, max_height)
    m = hero_metrics(groups, rect.width, limit, labels=labels)
    label_font = load_font("4x6" if m.height >= 13 else "tom-thumb")  # noqa: PLR2004
    label_height = label_font.ink_box("A")
    block = m.height + (LABEL_GAP + label_height.height if labels and label_height else 0)
    total = m.width(groups)
    x = rect.x + (rect.width - total) // 2
    top = rect.y + (rect.height - block) // 2
    for group in groups:
        pen = x - m.lead
        for ch in group.value:
            canvas.text(pen, top - m.top, ch, m.font, color, scale=m.scale)
            pen += m.cell
        if labels and label_height is not None:
            cx = x + (m.group_width(group.value) + 1) // 2
            ly = top + m.height + LABEL_GAP - label_height.top
            canvas.text(cx, ly, group.label, label_font, label_color, align=Align.CENTER)
        x += m.group_width(group.value) + m.gap
    return Rect(rect.x + (rect.width - total) // 2, top, total, block)


def draw_word(canvas: Canvas, rect: Rect, word: str, color: RGB) -> Rect:
    """One word as large as fits ``rect`` (``TODAY``, ``DONE``), centred; returns its ink."""
    for name, sc in HERO_STYLES:
        font = load_font(name)
        box = font.ink_box(word, sc)
        if box is not None and box.width <= rect.width and box.height <= rect.height:
            break
    else:
        font, sc = load_font("tom-thumb"), 1
        box = font.ink_box(word, sc)
    if box is None:
        return Rect(rect.x, rect.y, 0, 0)
    x = rect.x + (rect.width - box.width) // 2
    y = rect.y + (rect.height - box.height) // 2
    canvas.text(x - box.left, y - box.top, word, font, color, scale=sc)
    return Rect(x, y, box.width, box.height)
