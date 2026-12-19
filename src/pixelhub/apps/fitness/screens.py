"""The left instrument tracks the week. The right lists the imported sessions."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from pixelhub.apps.fitness.model import FitnessConfig, Week
from pixelhub.apps.native import paper_pair
from pixelhub.render import Align, Canvas, load_font
from pixelhub.sdk import DataState, Freshness, RenderContext, RenderProfile
from pixelhub.sdk.hires import EINK_MIN_TEXT, Style, cap, draw_fitted, style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page
from pixelhub.sdk.panels import stack
from pixelhub.sdk.screen import ACCENT, FAINT, GOOD, LABEL, TEXT, Rect, draw_frame, fit_text
from pixelhub.sdk.widgets import page_index

if TYPE_CHECKING:
    from pixelhub.render import RGB

COMPACT = 96
SMALL = 48
NARROW = 300
MIN_DETAIL_ROW = 15
KILOMETRES_PER_MILE = 1.609344


def _distance(km: float | None, ctx: RenderContext) -> str:
    if km is None:
        return "--"
    imperial = ctx.preferences.units == "imperial"
    n = km / KILOMETRES_PER_MILE if imperial else km
    return f"{n:.2f}".rstrip("0").rstrip(".") + ("mi" if imperial else "km")


def _time(seconds: int | None) -> str:
    if seconds is None:
        return "--"
    minutes, sec = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02}m" if hours else f"{minutes}m{sec:02}s"


def _race(week: Week) -> str:
    if week.race_days is None:
        return "--"
    return f"{week.race_days}d" if week.race_days else "TODAY"


def _progress(canvas: Canvas, rect: Rect, value: float | None, *, ink: RGB, track: RGB) -> None:
    if value is None:
        return
    canvas.rect(rect.x, rect.y, rect.width, rect.height, track)
    width = round((rect.width - 2) * min(100, value) / 100)
    if width:
        canvas.rect(rect.x + 1, rect.y + 1, width, max(1, rect.height - 2), ink, filled=True)


def _matrix(canvas: Canvas, ctx: RenderContext, c: FitnessConfig, w: Week) -> None:
    compact = canvas.width < COMPACT or canvas.height < SMALL
    second = page_index(ctx.now, 10, 2) == 1
    body = draw_frame(
        canvas,
        ctx,
        title="RECENT" if second else "THIS WEEK",
        rule=GOOD,
        footer="IMPORTED ACTIVITIES"
        if w.recent
        else ("WAITING FOR IMPORT" if c.push_key else "SET PUSH KEY"),
        data=Freshness(DataState.OK, simulated=w.simulated),
    )
    if second:
        lines = [
            s.sport.upper()
            + " "
            + _distance(s.distance_km, ctx)
            + ("" if compact else "   " + _time(s.duration_seconds))
            for s in w.recent
        ]
        if not lines:
            lines = ["NO IMPORT"]
        if w.race_days is not None:
            lines.append(
                fit_text(c.race_name.upper(), load_font("4x6"), body.width - 30) + " " + _race(w)
            )
    else:
        dist = _distance(w.distance_km, ctx)
        goal = _distance(c.goal_km, ctx) if c.goal_km else ""
        duration = _time(w.duration_seconds)
        lines = [
            dist + (" / " + goal if goal else ""),
            duration + (" / " + _time(c.goal_minutes * 60) if c.goal_minutes else ""),
            f"{w.sessions or '--'} SESSIONS",
        ]
        if w.goal_percent is not None:
            _progress(
                canvas,
                Rect(body.x, body.bottom - 5, body.width, 4),
                w.goal_percent,
                ink=GOOD,
                track=FAINT,
            )
            body = Rect(body.x, body.y, body.width, body.height - 5)
    for i, (row, line) in enumerate(zip(body.rows(len(lines)), lines, strict=True)):
        font = load_font("4x6" if compact else "5x8")
        if font.text_width(line) > row.width:
            font = load_font("4x6")
        ink = (
            ACCENT
            if second and i == len(lines) - 1 and w.race_days is not None
            else TEXT
            if i == 0
            else LABEL
        )
        canvas.text(
            row.x + row.width // 2,
            row.y + (row.height - font.line_height) // 2,
            fit_text(line, font, row.width),
            font,
            ink,
            align=Align.CENTER,
        )


def _week(canvas: Canvas, style: Style, rect: Rect, ctx: RenderContext, w: Week) -> None:
    top, middle, lower = stack(rect, [1.0, 2.0, 1.0])
    x = rect.x + rect.width // 2
    size = max(7, min(middle.height, rect.width // 3))
    tag = max(EINK_MIN_TEXT if style.eink else 7, min(top.height * 2 // 3, rect.width // 10))
    draw_fitted(
        canvas,
        style,
        x,
        top.y + (top.height + cap(tag)) // 2,
        f"{w.sessions or '--'} SESSIONS",
        size=tag,
        width=rect.width,
        align=Align.CENTER,
        color=style.muted,
    )
    draw_fitted(
        canvas,
        style,
        x,
        middle.y + (middle.height + cap(size)) // 2,
        _distance(w.distance_km, ctx),
        size=size,
        width=rect.width,
        weight="semibold",
        align=Align.CENTER,
    )
    draw_fitted(
        canvas,
        style,
        x,
        lower.y + (lower.height + cap(tag)) // 2,
        _time(w.duration_seconds),
        size=tag,
        width=rect.width,
        align=Align.CENTER,
        color=style.good,
        weight="semibold",
    )


def _details(
    canvas: Canvas, style: Style, rect: Rect, entries: list[tuple[str, str, float | None]]
) -> None:
    for row, (label, value, pct) in zip(rect.rows(len(entries)), entries, strict=True):
        tag = max(7, min(round(row.height * 0.50), rect.width // 14))
        size = max(7, min(round(row.height * 0.63), rect.width // 10))
        height = max(3, row.height // 8) if pct is not None else 1
        if style.eink and tag < EINK_MIN_TEXT:
            area = Rect(row.x, row.y, row.width, row.height - height)
            paper_pair(canvas, style, area, label, value)
        else:
            y = row.y + round(row.height * 0.44)
            draw_fitted(
                canvas,
                style,
                row.x,
                y + cap(tag) // 2,
                label,
                width=round(row.width * 0.45),
                min_size=7,
                size=tag,
                color=style.muted,
                weight="semibold",
            )
            draw_fitted(
                canvas,
                style,
                row.right,
                y + cap(size) // 2,
                value,
                width=round(row.width * 0.52),
                min_size=7,
                size=size,
                align=Align.RIGHT,
                weight="semibold",
                color=style.good if pct is not None else style.text,
            )
        if pct is not None:
            _progress(
                canvas,
                Rect(row.x, row.bottom - height, row.width, height),
                pct,
                ink=style.good,
                track=style.border,
            )
        else:
            canvas.hline(row.x, row.bottom - 1, row.width, style.border)


def draw(canvas: Canvas, ctx: RenderContext, c: FitnessConfig, w: Week) -> None:
    if ctx.profile is RenderProfile.MATRIX:
        _matrix(canvas, ctx, c, w)
        return
    style = style_for(ctx)
    narrow = canvas.width < NARROW
    body = draw_page(
        canvas,
        ctx,
        style,
        title=("SIM " if w.simulated and narrow else "") + "This week",
        context="" if narrow else "FITNESS",
        footer="" if narrow else ("IMPORTED ACTIVITIES" if w.recent else "NO IMPORT"),
        updated=datetime.fromisoformat(w.updated) if w.updated else None,
        status=style.good,
        data=Freshness(DataState.OK, simulated=w.simulated and not narrow),
    )
    portrait = body.height > body.width
    summary, info = stack(
        body,
        [1.0, 2.0] if portrait else [1.0, 1.35],
        gap=max(4, body.width // 24),
        vertical=portrait,
    )
    _week(canvas, style, summary, ctx, w)
    rows: list[tuple[str, str, float | None]] = []
    if c.goal_km:
        rows.append(("GOAL", _distance(c.goal_km, ctx), w.goal_percent))
    if c.goal_minutes:
        label = "TIME" if style.eink and info.width < EINK_MIN_TEXT * 9 else "TIME GOAL"
        rows.append((label, _time(c.goal_minutes * 60), w.time_percent))
    room = max(1, info.height // MIN_DETAIL_ROW - len(rows) - int(w.race_days is not None))
    rows.extend(
        (item.sport.upper() + " " + item.day[5:], _distance(item.distance_km, ctx), None)
        for item in w.recent[:room]
    )
    if not w.recent:
        rows.append(("IMPORT", "--", None))
    if w.race_days is not None:
        rows.append((c.race_name.upper(), _race(w), None))
    _details(canvas, style, info, rows)
    apply_burn_in_shift(canvas, ctx)
