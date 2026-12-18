"""One provider per page, with the quota ring and the time remaining side by side."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from PIL import ImageDraw

from pixelhub.render import Align, Canvas, load_font
from pixelhub.sdk import DataState, Freshness, RenderContext, RenderProfile
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page, draw_page_notice
from pixelhub.sdk.screen import (
    ALERT,
    CAUTION,
    FAINT,
    LABEL,
    TEXT,
    Rect,
    draw_frame,
    draw_notice,
    fit_text,
)

if TYPE_CHECKING:
    from pixelhub.apps.ai_usage.model import History, View
    from pixelhub.render import RGB

COMPACT_WIDTH = 96
COMPACT_HEIGHT = 48
PERCENT = 100


def duration(at: datetime | None, now: datetime) -> str:
    if at is None:
        return "--"
    minutes = math.ceil((at - now).total_seconds() / 60)
    if minutes <= 0:
        return "NOW"
    hours, mins = divmod(minutes, 60)
    days, hrs = divmod(hours, 24)
    if days:
        return f"{days}d {hrs}h"
    return f"{hrs}h {mins:02}m" if hrs else f"{mins}m"


def amount(value: float | None) -> str:
    if value is None:
        return "--"
    if 0 < value < 0.01:  # noqa: PLR2004
        return "<0.01"
    if value >= 10000:  # noqa: PLR2004
        return f"{value:.3g}"
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _percent(p: float | None) -> str:
    return "--" if p is None else f"{math.floor(p)}%"


def _ring(
    canvas: Canvas, rect: Rect, percent: float | None, ink: RGB, track: RGB, *, paper: bool = False
) -> None:
    painter = ImageDraw.Draw(canvas.image)
    diameter = min(rect.width, rect.height)
    x = rect.x + (rect.width - diameter) // 2
    y = rect.y + (rect.height - diameter) // 2
    box = x, y, x + diameter - 1, y + diameter - 1
    stroke = max(2, diameter // 14)
    painter.ellipse(box, outline=track, width=1 if paper else stroke)
    if percent:
        painter.arc(box, -90, -90 + min(PERCENT, percent) * 3.6, fill=ink, width=stroke)


def _matrix(canvas: Canvas, ctx: RenderContext, view: View, number: str, warning: int) -> None:
    history = view.history
    if not history:
        body = draw_frame(canvas, ctx, title="AI USAGE")
        draw_notice(canvas, body, "--", [view.notice.upper()])
        return
    u = history.usage
    rate, full, _ = history.forecast()
    reset = duration(u.window.end if u.window else None, ctx.now)
    ink = ALERT if (u.percent or 0) >= warning else CAUTION
    estimate = " EST" if u.estimated else ""
    body = draw_frame(
        canvas,
        ctx,
        title=("EST " if u.estimated else "") + u.provider.upper(),
        context=number,
        rule=ink,
        footer=f"{amount(u.used)} / {amount(u.limit)} {u.unit}{estimate}",
        data=Freshness(DataState.OK, simulated=view.simulated),
    )
    tiny = canvas.width < COMPACT_WIDTH or canvas.height < COMPACT_HEIGHT
    gauge, info = body.columns([min(body.height, body.width // 3), 0], gap=3)
    _ring(canvas, gauge, u.percent, ink, FAINT)
    small = load_font("4x6")
    big = load_font("5x8") if not tiny else small
    center = _percent(u.percent)
    large = load_font("6x10") if not tiny else small
    font = large if large.text_width(center) <= gauge.width - 6 else small
    canvas.text(
        gauge.x + gauge.width // 2,
        gauge.y + (gauge.height - font.line_height) // 2,
        fit_text(center, font, gauge.width - 3),
        font,
        TEXT,
        align=Align.CENTER,
    )
    if tiny:
        lines = (
            f"{amount(u.used)} {u.unit}",
            f"RST {reset.split()[0]}",
            f"EST {duration(full, ctx.now).split()[0]}",
        )
    else:
        lines = (
            f"RESET {reset}",
            f"EST FULL {duration(full, ctx.now)}",
            f"EST {amount(rate)} {u.unit}/h",
        )
    for row, line, color in zip(info.rows(3), lines, (TEXT, ink, LABEL), strict=True):
        canvas.text(
            row.x,
            row.y + (row.height - big.line_height) // 2,
            fit_text(line, big, row.width),
            big,
            color,
        )


def _trend(canvas: Canvas, style: Style, rect: Rect, history: History) -> None:
    points = history.points
    if len(points) < 2:  # noqa: PLR2004
        return
    low, high = min(y for _, y in points), max(y for _, y in points)
    scale = max(high - low, 1e-12)
    span = points[-1][0] - points[0][0]
    xy = [
        (
            rect.x + round((t - points[0][0]) * (rect.width - 1) / span),
            rect.bottom - 2 - round((v - low) * (rect.height - 4) / scale),
        )
        for t, v in points
    ]
    painter = ImageDraw.Draw(canvas.image)
    painter.line(xy, fill=style.accent, width=max(2, rect.height // 22))
    for x, y in xy:
        painter.ellipse((x - 2, y - 2, x + 2, y + 2), fill=style.text)


def _details(canvas: Canvas, style: Style, rect: Rect, history: History, now: datetime) -> None:
    u = history.usage
    rate, full, month = history.forecast()
    m = Metrics.of(canvas.width, canvas.height)
    estimate = " EST" if u.estimated else ""
    used = f"{amount(u.used)} / {amount(u.limit)} {u.unit}{estimate}"
    until = "Reached" if (u.percent or 0) >= PERCENT else duration(full, now)
    entries = [
        ("USED / LIMIT", used),
        ("RESETS IN", duration(u.window.end if u.window else None, now)),
        ("RATE / H  EST", f"{amount(rate)} {u.unit}" if rate is not None else "--"),
        ("FULL IN  EST", until),
    ]
    if u.unit == "USD" and u.window and u.window.monthly():
        entries.append(("MONTH END  EST", f"${amount(month)}" if month is not None else "--"))
    elif u.sessions is not None:
        entries.append(("SESSIONS", str(u.sessions)))
    compact = rect.width < m.em * 13 or rect.height < m.em * 7
    if compact:
        entries = [
            ("USED" + estimate, f"{amount(u.used)} {u.unit}"),
            ("RESET", duration(u.window.end if u.window else None, now)),
            ("EST IN", until),
        ]
    trend = len(history.points) > 1 and (
        not compact or rect.height >= 2 * m.em * (len(entries) + 1)
    )
    rows = rect.rows(len(entries) + int(trend))
    for row, (label, value) in zip(rows[: len(entries)], entries, strict=True):
        size = min(round(row.height * (0.69 if compact else 0.59)), round(m.em * 1.4))
        tag = min(m.label_for(style), size)
        baseline = row.y + row.height // 2
        draw_fitted(
            canvas,
            style,
            row.x,
            baseline + cap(tag) // 2,
            label,
            width=row.width * 44 // 100,
            size=tag,
            color=style.muted,
            weight="semibold",
        )
        draw_fitted(
            canvas,
            style,
            row.right,
            baseline + cap(size) // 2,
            value,
            width=row.width * 54 // 100,
            size=size,
            align=Align.RIGHT,
            weight="semibold",
        )
        canvas.hline(row.x, row.bottom - 1, row.width, style.border)
    if trend:
        _trend(canvas, style, rows[-1].inset(3, 3), history)


def draw(
    canvas: Canvas, ctx: RenderContext, view: View, index: int, count: int, *, warning: int
) -> None:
    number = f"{index + 1}/{count}" if count > 1 else ""
    if ctx.profile is RenderProfile.MATRIX:
        _matrix(canvas, ctx, view, number, warning)
        return
    style = style_for(ctx)
    h = view.history
    if not h:
        body = draw_page(canvas, ctx, style, title="AI usage", context=number, footer=view.source)
        draw_page_notice(canvas, style, body, "--", [view.notice])
        return
    u = h.usage
    m = Metrics.of(canvas.width, canvas.height)
    ink = style.alert if (u.percent or 0) >= warning else style.accent
    footer = "AI USAGE" if u.sessions is None else f"{u.sessions} sessions"
    header_sim = view.simulated and canvas.width < m.em * 14
    body = draw_page(
        canvas,
        ctx,
        style,
        title=("SIM " if header_sim else "") + u.provider,
        context="" if header_sim else number,
        footer=footer if canvas.width > m.em * 14 else "",
        status=ink,
        updated=datetime.fromtimestamp(h.points[-1][0], UTC),
        data=Freshness(DataState.OK, simulated=view.simulated and not header_sim),
    )
    if body.height > body.width:
        ring_height = min(body.width, body.height * 45 // 100)
        gauge = Rect(body.x, body.y, body.width, ring_height)
        detail = Rect(body.x, gauge.bottom + m.gap, body.width, body.height - ring_height - m.gap)
    else:
        gauge, detail = body.columns([body.width * 37 // 100, 0], gap=2 * m.gap)
    diameter = min(gauge.width, gauge.height)
    _ring(canvas, gauge, u.percent, ink, style.border, paper=style.eink)
    x, y = gauge.x + gauge.width // 2, gauge.y + gauge.height // 2
    size = round(diameter * 0.29)
    draw_fitted(
        canvas,
        style,
        x,
        y + cap(size) // 3,
        _percent(u.percent),
        size=size,
        width=round(diameter * 0.74),
        align=Align.CENTER,
        weight="semibold",
    )
    draw_fitted(
        canvas,
        style,
        x,
        y + round(diameter * 0.24),
        "USED EST" if u.estimated else "USED",
        width=diameter // 2,
        size=min(m.em, diameter // 8),
        align=Align.CENTER,
        color=style.muted,
    )
    _details(canvas, style, detail, h, ctx.now)
    apply_burn_in_shift(canvas, ctx)
