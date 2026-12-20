"""One composed front page for paper and colour, or a sequence of LED headlines."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from datetime import date, datetime

from pixelhub.apps.weather_hires import icon_name
from pixelhub.sdk import Align, Canvas, Rect, RenderContext, load_font
from pixelhub.sdk.hires import (
    Metrics,
    Style,
    cap,
    draw_fitted,
    draw_text,
    ellipsize,
    style_for,
    wrap,
)
from pixelhub.sdk.icons import draw_icon
from pixelhub.sdk.page import updated_text
from pixelhub.sdk.screen import CAUTION, LABEL, TEXT, fit_text

COMPACT = 42
PAIR = 2
SHORT = 180
MIN_COLUMN_WIDTH = 400
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class Edition:
    date: date
    masthead: str
    source: str
    items: tuple[str, ...]
    events: tuple[str, ...]
    note: str
    location: str
    temperature: str
    condition: str
    weather_code: int | None
    is_day: bool
    simulated: bool
    stale: bool
    fetched_at: datetime | None

    @property
    def flag(self) -> str:
        return " ".join(word for word, on in (("SIM", self.simulated), ("STALE", self.stale)) if on)


def matrix(canvas: Canvas, ctx: RenderContext, ed: Edition) -> None:
    w, h = canvas.width, canvas.height
    compact = h < COMPACT
    small = load_font("4x6" if compact else "5x8")
    font = load_font("4x6" if compact else "6x10")
    day = ed.date
    header = f"{day:%d} {MONTHS[day.month - 1].upper()}" if compact else ed.masthead.upper()
    canvas.text(1, 0, fit_text(header, small, w - small.text_width(ed.flag) - 3), small, CAUTION)
    canvas.text(w - 1, 0, ed.flag, small, CAUTION, align=Align.RIGHT)
    canvas.hline(0, small.line_height, w, LABEL)
    first = small.line_height + 2
    bottom = h - small.line_height - 2
    rows = max(1, (bottom - first) // font.line_height)
    pages: list[tuple[str, list[str]]] = []
    sections = [(ed.source, item) for item in ed.items]
    sections.extend(("Today", event) for event in ed.events)
    if ed.note:
        sections.append(("Reminder", ed.note))
    if ed.location:
        sections.append(("Open-Meteo", f"{ed.location} {ed.temperature} {ed.condition}"))
    for source, text in sections:
        lines = textwrap.wrap(
            text.upper(), max(1, (w - 2) // font.text_width("A")), break_on_hyphens=False
        ) or ["--"]
        pages.extend((source, lines[i : i + rows]) for i in range(0, len(lines), rows))
    source, lines = pages[int(ctx.now.timestamp() // 12) % len(pages)]
    first += (bottom - first - len(lines) * font.line_height) // 2
    for i, line in enumerate(lines):
        canvas.text(1, first + i * font.line_height, line, font, TEXT)
    canvas.hline(0, bottom, w, LABEL)
    canvas.text(1, bottom + 2, fit_text(source.upper(), small, w - 2), small, CAUTION)


def _masthead(canvas: Canvas, style: Style, m: Metrics, ed: Edition) -> int:
    margin = m.margin
    width = m.width - 2 * margin
    label = m.label_for(style)
    size = min(m.em * 3, m.height // 7)
    y = margin + cap(size)
    draw_fitted(
        canvas,
        style,
        m.width // 2,
        y,
        ed.masthead,
        width=width,
        size=size,
        align=Align.CENTER,
        weight="semibold",
    )
    y += size // 3
    canvas.hline(margin, y, width, style.text)
    y += label + 3
    day = ed.date
    stamp = f"{DAYS[day.weekday()]}  {day.day} {MONTHS[day.month - 1]} {day.year}"
    draw_fitted(
        canvas, style, margin, y, stamp, width=width * 2 // 3, size=label, weight="semibold"
    )
    draw_fitted(
        canvas,
        style,
        m.width - margin,
        y,
        f"NO. {day:%j}",
        width=width // 3,
        size=label,
        align=Align.RIGHT,
        weight="semibold",
        color=style.accent,
    )
    y += m.gap
    canvas.rect(margin, y, width, 2, style.text, filled=True)
    return y + m.gap + 2


def _news(canvas: Canvas, style: Style, m: Metrics, box: Rect, ed: Edition) -> None:
    label = m.label_for(style)
    draw_fitted(
        canvas,
        style,
        box.x,
        box.y + cap(label),
        ed.source.upper(),
        size=label,
        width=box.width,
        color=style.accent,
        weight="semibold",
    )
    y = box.y + label + m.gap
    size = max(label, min(m.em * 2, (box.bottom - y) // 3))
    rows = max(1, min(3, (box.bottom - y) // (size + 2)))
    # Break a two-line lead at the midpoint if that avoids a one-word orphan.
    lines = wrap(ed.items[0], size, box.width, "semibold")
    if len(lines) == PAIR and len(lines[0]) > 2 * len(lines[1]):
        narrower = wrap(ed.items[0], size, box.width * 4 // 5, "semibold")
        if len(narrower) == len(lines):
            lines = narrower
    if len(lines) > rows:
        lines[rows - 1] = ellipsize(lines[rows - 1] + "…", size, box.width, "semibold")
    for line in lines[:rows]:
        draw_text(canvas, style, box.x, y + cap(size), line, size=size, weight="semibold")
        y += size + 2
    for headline in ed.items[1:]:
        if y + m.gap * 2 + label > box.bottom:
            break
        y += m.gap
        canvas.hline(box.x, y, box.width, style.border)
        y += m.gap
        size = min(round(1.15 * m.em), box.bottom - y)
        draw_fitted(canvas, style, box.x, y + cap(size), headline, size=size, width=box.width)
        y += size


def _local(canvas: Canvas, style: Style, m: Metrics, box: Rect, ed: Edition) -> None:
    x, y, width = box.x, box.y, box.width
    label = m.label_for(style)
    if ed.location:
        icon = icon_name(ed.weather_code, is_day=ed.is_day)
        size = min(m.em * 3, width // 3, box.height // 3)
        if icon:
            draw_icon(canvas, style, icon, x, y, size=size)
        left = x + size + m.gap if icon else x
        draw_fitted(
            canvas,
            style,
            left,
            y + cap(label),
            ed.location.upper(),
            size=label,
            width=box.right - left,
            weight="semibold",
            color=style.accent,
        )
        draw_fitted(
            canvas,
            style,
            left,
            y + max(size * 3 // 4, 2 * label),
            f"{ed.temperature}  {ed.condition.capitalize()}",
            size=m.title,
            width=box.right - left,
            weight="semibold",
        )
        y += max(size, label * 2) + m.gap
    gap = m.gap // 2 if m.wide else m.gap
    for heading, lines in (("Reminder", (ed.note,) if ed.note else ()), ("Today", ed.events)):
        if not lines or y + label * 2 + 2 * gap > box.bottom:
            continue
        canvas.hline(x, y, width, style.border)
        y += gap
        draw_text(
            canvas,
            style,
            x,
            y + cap(label),
            heading.upper(),
            size=label,
            color=style.accent,
            weight="semibold",
            tracking=0.08,
        )
        left = x
        if m.wide:
            left += width // 3
        else:
            y += label + gap
        for line in lines:
            if y + label > box.bottom:
                break
            size = min(label if m.wide else m.title, box.bottom - y)
            draw_fitted(canvas, style, left, y + cap(size), line, width=box.right - left, size=size)
            y += size + gap // 2


def newspaper(canvas: Canvas, ctx: RenderContext, ed: Edition) -> None:
    if canvas.height < SHORT:
        _strip(canvas, ctx, ed)
        return
    style = style_for(ctx)
    m = Metrics.of(canvas.width, canvas.height)
    canvas.fill(style.background)
    y = _masthead(canvas, style, m, ed)
    label = m.label_for(style)
    end = m.height - m.margin - label - m.gap
    width = m.width - 2 * m.margin
    gap = m.gap
    canvas.hline(m.margin, end, width, style.text)
    footer_y = m.height - m.margin
    draw_fitted(
        canvas,
        style,
        m.margin,
        footer_y,
        updated_text(ed.fetched_at, ctx),
        width=width // 2,
        size=label,
        color=style.muted,
    )
    draw_fitted(
        canvas,
        style,
        m.width - m.margin,
        footer_y,
        ed.flag,
        width=width // 2,
        size=label,
        color=style.caution,
        weight="semibold",
        align=Align.RIGHT,
    )
    body = Rect(m.margin, y, width, max(1, end - y - gap))
    if not (ed.note or ed.location or ed.events) or (
        m.width < MIN_COLUMN_WIDTH and body.height < SHORT
    ):
        _news(canvas, style, m, body, ed)
        return
    if m.width < MIN_COLUMN_WIDTH or m.tall:
        news, local = body.rows(2, gap * 2)
        canvas.hline(m.margin, news.bottom + gap, width, style.text)
    else:
        news, local = body.columns((width * 3 // 5, 0), gap * 3)
        canvas.vline(news.right + gap * 3 // 2, y, body.height, style.text)
    _news(canvas, style, m, news, ed)
    _local(canvas, style, m, local, ed)


def _strip(canvas: Canvas, ctx: RenderContext, ed: Edition) -> None:
    style = style_for(ctx)
    canvas.fill(style.background)
    size = min(13, canvas.height // 4)
    margin = max(2, size // 3)
    w = canvas.width - 2 * margin
    draw_fitted(
        canvas,
        style,
        margin,
        margin + cap(size),
        ed.masthead,
        width=w * 2 // 3,
        size=size,
        weight="semibold",
    )
    draw_fitted(
        canvas,
        style,
        canvas.width - margin,
        margin + cap(size),
        ed.flag,
        width=w // 3,
        size=size,
        color=style.caution,
        align=Align.RIGHT,
    )
    y = size + 2 * margin
    canvas.hline(margin, y, w, style.text)
    bottom = canvas.height - size - margin * 2
    lines = wrap(ed.items[0], size, w, "semibold")
    for line in lines[: max(1, (bottom - y) // (size + 2))]:
        draw_text(canvas, style, margin, y + margin + cap(size), line, size=size, weight="semibold")
        y += size + 2
    draw_fitted(canvas, style, margin, canvas.height - margin, ed.source, width=w // 2, size=size)
    draw_fitted(
        canvas,
        style,
        canvas.width - margin,
        canvas.height - margin,
        updated_text(ed.fetched_at, ctx),
        width=w // 2,
        size=size,
        align=Align.RIGHT,
    )
