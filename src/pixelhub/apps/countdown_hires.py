"""The countdown's native page for e-paper and colour screens.

The current target as large numbers (days, hours, minutes; seconds on colour
screens only), its date, and the other targets as a short list. Paper counts in
whole minutes (rounded up, so it never claims a minute early) and changes once a
minute; with ``display: days`` it changes at local midnight.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from pixelhub.render import Align
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, draw_label, draw_text, fit_size
from pixelhub.sdk.page import section_label
from pixelhub.sdk.panels import HCell, HCol, panel, stack, table
from pixelhub.sdk.screen import Rect

if TYPE_CHECKING:
    from pixelhub.apps.countdown import Reading
    from pixelhub.render import RGB, Canvas
    from pixelhub.sdk.panels import Cell

Group = tuple[str, str]


def groups(reading: Reading, *, days_only: bool, seconds: bool) -> list[Group]:
    """``[("34", "days"), ("09", "hours"), ...]``; paper rounds up to whole minutes."""
    if days_only:
        n = abs(reading.days)
        return [(str(n), "day" if n == 1 else "days")]
    total = reading.seconds if seconds else math.ceil(reading.seconds / 60) * 60
    d, rest = divmod(total, 86400)
    h, rest = divmod(rest, 3600)
    mins, secs = divmod(rest, 60)
    out = [(f"{h:02d}", "hours"), (f"{mins:02d}", "minutes")]
    if d:
        out.insert(0, (str(d), "day" if d == 1 else "days"))
    if seconds:
        out.append((f"{secs:02d}", "seconds"))
    return out


def when_text(reading: Reading) -> str:
    at = reading.target.at
    if at.hour == at.minute == 0:
        return f"{at:%A %d %B %Y}"
    return f"{at:%A %d %B %Y, %H:%M}"


def label_text(reading: Reading) -> str:
    text = reading.target.label
    return text.title() if text.isupper() else text


def draw(
    canvas: Canvas,
    style: Style,
    body: Rect,
    current: Reading,
    *,
    others: list[Reading],
    days_only: bool,
    colour: RGB,
) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    list_h = 0
    if others:
        list_h = min(len(others), 3) * round(m.em * 1.75) + cap(m.small) + m.gap * 3
    if not others:
        hero, rest = body, None
    elif m.wide:  # a strip: the numbers beside the list
        hero, rest = stack(body, [0.58, 0.42], gap=m.gap * 3, vertical=False)
    else:
        hero, rest = stack(body, [1.0, list_h], gap=m.gap * 2)
    _hero(canvas, style, hero, current, days_only=days_only, colour=colour)
    if rest is not None:
        inner = (
            panel(canvas, style, rest, title="Also counting")
            if not style.eink
            else _section(canvas, style, rest)
        )
        rows: list[list[Cell]] = [
            [label_text(r), f"{r.target.at:%a %d %b}", HCell(_short(r), "strong")]
            for r in others[:3]
        ]
        size = m.label_for(style) if style.eink else m.em
        table(
            canvas,
            style,
            inner,
            [HCol(1.0), HCol(1.0), HCol(1.0, Align.RIGHT)],
            rows,
            size=size,
            header=False,
        )


def _section(canvas: Canvas, style: Style, rect: Rect) -> Rect:
    y = section_label(canvas, style, rect.x, rect.y, "Also counting", width=rect.width)
    return Rect(rect.x, y, rect.width, rect.bottom - y)


def _short(r: Reading) -> str:
    if r.phase == "today":
        return "Today"
    days = abs(r.days)
    word = "day" if days == 1 else "days"
    return f"{days} {word} ago" if r.phase == "after" else f"in {days} {word}"


def _hero(
    canvas: Canvas, style: Style, rect: Rect, reading: Reading, *, days_only: bool, colour: RGB
) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    label = m.label_for(style) if style.eink else m.small
    ink = (
        style.signal(colour)
        if reading.phase == "before"
        else style.muted
        if not style.eink
        else style.text
    )
    if reading.phase == "today":
        size = fit_size(
            "Today", rect.width, max_size=400, max_cap=round(rect.height * 0.6), weight="semibold"
        )
        y = rect.y + (rect.height + cap(size)) // 2
        draw_text(
            canvas,
            style,
            rect.x + rect.width // 2,
            y,
            "Today",
            size=size,
            color=style.good if not style.eink else style.text,
            weight="semibold",
            align=Align.CENTER,
        )
        return
    parts = groups(reading, days_only=days_only, seconds=not style.eink)
    gap = m.gap * 3
    head_h = cap(label) + m.gap * 2 if reading.phase == "after" else 0
    when_h = cap(m.em) + m.gap * 2
    columns = 2 if m.tall and len(parts) > 2 else len(parts)  # noqa: PLR2004
    rows = -(-len(parts) // columns)
    room = (rect.height - head_h - when_h - rows * (cap(label) + m.gap) - (rows - 1) * gap) // rows
    widest = max(len(p[0]) for p in parts)
    per = (rect.width - gap * (columns - 1)) // columns
    size = fit_size("0" * widest, per, max_size=400, max_cap=room, weight="semibold")
    row_h = cap(size) + m.gap + cap(label)
    block_h = head_h + rows * row_h + (rows - 1) * gap
    y = rect.y + max(0, (rect.height - when_h - block_h) // 2)
    if reading.phase == "after":
        draw_label(
            canvas,
            style,
            rect.x + rect.width // 2,
            y + cap(label),
            "Since",
            size=label,
            align=Align.CENTER,
        )
        y += head_h
    for r in range(rows):
        line = parts[r * columns : (r + 1) * columns]
        widths = [
            max(
                canvas.scaled_text_width(n, size, weight="semibold"),
                canvas.scaled_text_width(u, label),
            )
            for n, u in line
        ]
        total = sum(widths) + gap * (len(line) - 1)
        x = rect.x + (rect.width - total) // 2
        for (number, unit), w in zip(line, widths, strict=True):
            cx = x + w // 2
            draw_text(
                canvas,
                style,
                cx,
                y + cap(size),
                number,
                size=size,
                color=ink,
                weight="semibold",
                align=Align.CENTER,
            )
            draw_label(
                canvas,
                style,
                cx,
                y + cap(size) + m.gap + cap(label),
                unit,
                size=label,
                align=Align.CENTER,
            )
            x += w + gap
        y += row_h + gap
    draw_fitted(
        canvas,
        style,
        rect.x + rect.width // 2,
        rect.bottom - m.gap,
        when_text(reading),
        width=rect.width,
        size=m.em,
        color=style.muted,
        align=Align.CENTER,
    )
