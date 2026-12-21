"""Page furniture for high-resolution layouts, the counterpart of ``draw_frame``.

``draw_page`` draws the header (title, context), the status rule, the footer and
the freshness markers in either style and returns the body rectangle:

* **paper**: white page, black title, a solid rule, and a footer that says
  when the data was updated (``Updated 14:05``, or ``Updated --`` before the first
  reading). An e-paper panel keeps showing its last image after the server has gone.
  Stale data turns the stamp into an inverse ``STALE`` block; simulated data adds
  an outlined ``SIM`` box.
* **colour**: true black, a short accent bar under the title and a hairline rule;
  the footer is dim, stale shows as an amber chip, simulated as a violet one.

Also here: ``draw_page_notice`` for empty states, refresh helpers for
``next_change`` and the AMOLED burn-in shift.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from pixelhub.render import Align
from pixelhub.sdk.data import DataState, Freshness, format_age
from pixelhub.sdk.hires import (
    Metrics,
    Style,
    cap,
    draw_fitted,
    draw_label,
    draw_text,
    ellipsize,
    weight_for,
    width_of,
    wrap,
)
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pen

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pixelhub.render import RGB, Canvas
    from pixelhub.sdk.context import RenderContext


@dataclass(frozen=True, slots=True)
class PageLayout:
    """Where the furniture goes at one size."""

    header: Rect
    body: Rect
    footer: Rect | None
    title_size: int
    context_below: bool
    """Narrow pages put the context on a second header line."""


def page_layout(
    width: int, height: int, *, title: str, context: str, footer: bool = True
) -> PageLayout:
    m = Metrics.of(width, height)
    size = m.title
    inner = width - 2 * m.margin
    together = width_of(title, size, "semibold") + m.gap * 2 + width_of(context, m.label)
    below = bool(context) and together > inner
    header_h = cap(size) + (m.label + m.gap // 2 if below else 0)
    top = m.margin
    rule_y = top + header_h + m.gap
    foot_h = m.label + m.gap if footer else 0
    body_top = rule_y + m.gap + 2
    body_bottom = height - m.margin - foot_h - (m.gap if footer else 0)
    body = Rect(m.margin, body_top, inner, max(0, body_bottom - body_top))
    foot = (
        Rect(m.margin, height - m.margin - foot_h + m.gap // 2, inner, foot_h) if footer else None
    )
    return PageLayout(Rect(m.margin, top, inner, header_h), body, foot, size, below)


def clock_text(at: datetime | None, ctx: RenderContext) -> str:
    """Owner-local time (``14:05`` or ``2:05 pm``), or ``--`` for a missing reading."""
    if at is None:
        return "--"
    local = ctx.preferences.localize(at)
    if ctx.preferences.hour_format == 12:  # noqa: PLR2004
        return f"{local.hour % 12 or 12}:{local.minute:02d} {'am' if local.hour < 12 else 'pm'}"  # noqa: PLR2004
    return f"{local:%H:%M}"


def updated_text(at: datetime | None, ctx: RenderContext) -> str:
    return f"Updated {clock_text(at, ctx)}"


def draw_page(
    canvas: Canvas,
    ctx: RenderContext,
    style: Style,
    *,
    title: str,
    context: str = "",
    footer: str = "",
    data: Freshness | None = None,
    updated: datetime | None = None,
    status: RGB | None = None,
) -> Rect:
    """Fill the page, draw the furniture and return the body rectangle.

    ``updated`` is when the shown data was fetched. It defaults to now for computed
    pages. A waiting or failed feed without a timestamp shows ``--``.
    ``status`` colours the rule on colour screens (default accent).
    """
    canvas.fill(style.background)
    layout = page_layout(canvas.width, canvas.height, title=title, context=context)
    m = Metrics.of(canvas.width, canvas.height)
    head = layout.header
    baseline = head.y + cap(layout.title_size)
    state = data.state if data is not None else DataState.OK
    title_room = head.width if layout.context_below or not context else head.width * 2 // 3
    draw_fitted(
        canvas,
        style,
        head.x,
        baseline,
        title,
        width=title_room,
        size=layout.title_size,
        weight="semibold",
    )
    label = m.label_for(style)
    if context:
        if layout.context_below:
            y = head.bottom
            shown = ellipsize(context, label, head.width, weight_for(style, label, "regular"))
            draw_text(canvas, style, head.x, y, shown, size=label, color=style.muted)
        else:
            room = head.width - width_of(title, layout.title_size, "semibold") - m.gap * 2
            shown = ellipsize(context, label, room, weight_for(style, label, "regular"))
            draw_text(
                canvas,
                style,
                head.right,
                baseline,
                shown,
                size=label,
                color=style.muted,
                align=Align.RIGHT,
            )
    rule_y = head.bottom + m.gap
    _rule(canvas, style, rule_y, m, status if state is DataState.OK else style.faint)
    foot = layout.footer
    if foot is not None:
        if updated is None and (data is None or data.has_data):
            updated = ctx.now
        extra = _footer(canvas, ctx, style, foot, footer, data=data, updated=updated)
        if extra:
            return replace(layout.body, height=max(1, layout.body.height - extra))
    return layout.body


def _rule(canvas: Canvas, style: Style, y: int, m: Metrics, status: RGB | None) -> None:
    if style.eink:
        canvas.rect(m.margin, y, canvas.width - 2 * m.margin, 2, style.text, filled=True)
        return
    canvas.hline(m.margin, y, canvas.width - 2 * m.margin, style.border)
    canvas.rect(m.margin, y - 1, max(24, m.em * 2), 3, status or style.accent, filled=True)


def _footer(
    canvas: Canvas,
    ctx: RenderContext,
    style: Style,
    foot: Rect,
    text: str,
    *,
    data: Freshness | None,
    updated: datetime | None,
) -> int:
    """Return any extra row reserved above the badges on narrow displays."""
    m = Metrics.of(canvas.width, canvas.height)
    size = m.label_for(style)
    baseline = foot.bottom - max(1, (foot.height - cap(size)) // 2)
    right = foot.right
    stamp = updated_text(updated, ctx)
    stale = data is not None and data.state is DataState.STALE
    if data is not None and data.simulated:
        right = chip(canvas, style, right, baseline, "SIM", size=size, tone=style.sim) - m.gap // 2
    if stale and data is not None:
        label = f"STALE {format_age(data.age)}" if data.age is not None else "STALE"
        if width_of(label, size, "semibold") + 2 * max(3, size // 3) > right - foot.x:
            label = "STALE"
        right = (
            chip(
                canvas,
                style,
                right,
                baseline,
                label,
                size=size,
                tone=style.caution,
                solid=True,
            )
            - m.gap // 2
        )
    weight = weight_for(style, size, "regular")
    extra = 0
    if width_of(stamp, size, weight) > right - foot.x:
        stamp = clock_text(updated, ctx)
        if width_of(stamp, size, weight) > right - foot.x:
            extra = foot.height + m.gap
            baseline -= extra
            right = foot.right
            stamp = updated_text(updated, ctx)
            if width_of(stamp, size, weight) > foot.width:
                stamp = clock_text(updated, ctx)
    canvas.hline(
        foot.x,
        foot.y - extra - m.gap // 2 - 1,
        foot.width,
        style.text if style.eink else style.border,
    )
    stamp_w = draw_text(
        canvas, style, right, baseline, stamp, size=size, color=style.muted, align=Align.RIGHT
    )
    room = right - stamp_w - m.gap * 2 - foot.x
    if text and room > size * 2:
        shown = ellipsize(text, size, room, weight_for(style, size, "regular"))
        draw_text(canvas, style, foot.x, baseline, shown, size=size, color=style.muted)
    return extra


def chip(
    canvas: Canvas,
    style: Style,
    right: int,
    baseline: int,
    text: str,
    *,
    size: int,
    tone: RGB,
    solid: bool = False,
) -> int:
    """A small tag ending at ``right``: inverse (``solid``) or outlined. Returns its left edge."""
    pad = max(3, size // 3)
    width = width_of(text, size, "semibold") + 2 * pad
    top, height = baseline - cap(size) - pad, cap(size) + 2 * pad
    left = right - width
    if solid:
        canvas.rect(left, top, width, height, tone, filled=True)
        draw_text(
            canvas,
            style,
            left + pad,
            baseline,
            text,
            size=size,
            color=style.background,
            weight="semibold",
        )
    else:
        canvas.rect(left, top, width, height, tone)
        draw_text(
            canvas, style, left + pad, baseline, text, size=size, color=tone, weight="semibold"
        )
    return left


def _signal(canvas: Canvas, style: Style, area: Rect, state: DataState) -> None:
    """Draw the matrix beacon or warning sign with strokes scaled to the panel."""
    x = area.x + area.width / 2
    y = area.y + area.height / 2
    r = area.width * 0.44
    stroke = max(1, r * 0.11)
    with Pen(canvas, style, area) as pen:
        if state is DataState.ERROR:
            ink = style.caution
            apex = (x, y - r)
            pen.line([apex, (x + r, y + 0.8 * r), (x - r, y + 0.8 * r), apex], ink, stroke)
            pen.line([(x, y - r * 0.28), (x, y + r * 0.14)], ink, stroke * 1.2)
            pen.dot(x, y + r * 0.47, stroke * 0.8, ink)
        else:
            cy = y - r * 0.23
            for radius in (r, r * 0.61):
                for angle in (90, 270):
                    pen.arc(x, cy, radius, angle - 46, angle + 46, color=style.accent, width=stroke)
            pen.line([(x - r * 0.4, y + r), (x, cy), (x + r * 0.4, y + r)], style.accent, stroke)
            pen.line(
                [(x - r * 0.3, y + r * 0.72), (x + r * 0.3, y + r * 0.72)], style.accent, stroke
            )
            pen.dot(x, cy, r * 0.19, style.text)


def draw_page_notice(
    canvas: Canvas,
    style: Style,
    rect: Rect,
    message: str,
    detail: Sequence[str] = (),
    *,
    tone: RGB | None = None,
    signal: DataState | None = None,
) -> None:
    """A calm centred message for empty states (``Set location``, ``Waiting for data``)."""
    m = Metrics.of(canvas.width, canvas.height)
    size = min(round(m.em * 1.6), max(m.em, rect.height // 3))
    small = m.label_for(style) if style.eink else m.em
    lines = [line for d in detail for line in wrap(d, small, rect.width)]
    room = max(0, (rect.height - cap(size) - m.gap) // (small + m.gap // 2))
    lines = lines[:room]
    block = cap(size) + sum(small + m.gap // 2 for _ in lines) + (m.gap if lines else 0)
    cx = rect.x + rect.width // 2
    side = min(4 * m.em, rect.width, rect.height - block - 3 * m.gap)
    if signal is not None and side >= 2 * m.em:
        gap = side + m.gap
        top = rect.y + (rect.height - block - gap) // 2
        _signal(canvas, style, Rect(cx - side // 2, top, side, side), signal)
        rect = Rect(rect.x, rect.y + gap, rect.width, rect.height - gap)
    y = rect.y + (rect.height - block) // 2 + cap(size)
    draw_fitted(
        canvas,
        style,
        cx,
        y,
        message,
        width=rect.width,
        size=size,
        weight="semibold",
        color=tone,
        align=Align.CENTER,
    )
    y += m.gap + small
    for line in lines:
        draw_text(canvas, style, cx, y, line, size=small, color=style.muted, align=Align.CENTER)
        y += small + m.gap // 2


def draw_page_data_notice(canvas: Canvas, style: Style, rect: Rect, data: Freshness) -> bool:
    """If there is no data, say why in ``rect`` and return True; else draw nothing."""
    if data.has_data:
        return False
    if data.state is DataState.ERROR:
        draw_page_notice(
            canvas,
            style,
            rect,
            data.failure_label,
            ["Retrying"],
            tone=style.caution,
            signal=data.state,
        )
    else:
        draw_page_notice(canvas, style, rect, "Waiting for data", signal=data.state)
    return True


def section_label(canvas: Canvas, style: Style, x: int, y: int, text: str, *, width: int) -> int:
    """A small letter-spaced heading with a hairline to ``x + width``; returns the y below it."""
    m = Metrics.of(canvas.width, canvas.height)
    size = m.label_for(style) if style.eink else m.small
    baseline = y + cap(size)
    used = draw_label(canvas, style, x, baseline, text, size=size)
    line_x = x + used + m.gap
    if line_x < x + width:
        canvas.hline(
            line_x,
            baseline - cap(size) // 2,
            x + width - line_x,
            style.border if not style.eink else style.text,
        )
    return baseline + m.gap


# -- refresh ---------------------------------------------------------------------------------


def next_minute(now: datetime) -> datetime:
    """The next whole minute: the earliest a paper page should change."""
    return now.replace(second=0, microsecond=0) + timedelta(minutes=1)


def next_boundary(now: datetime, minutes: int) -> datetime:
    """The next multiple of ``minutes`` past the hour (UTC-aligned, e.g. every 5 minutes)."""
    step = max(1, minutes) * 60
    seconds = int(now.timestamp())
    return datetime.fromtimestamp(seconds - seconds % step + step, now.tzinfo)


def quantise(value: float, step: float) -> float:
    """``value`` rounded to a multiple of ``step``: volatile numbers stop churning paper."""
    return round(value / step) * step


# -- AMOLED care ---------------------------------------------------------------------------

_SHIFTS = ((0, 0), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))


def burn_in_offset(ctx: RenderContext) -> tuple[int, int]:
    """A 1-px offset that moves once a minute through nine positions on OLED and AMOLED
    displays (static edges otherwise wear in); (0, 0) everywhere else."""
    caps = ctx.capabilities
    if caps is None or caps.technology not in {"oled", "amoled"}:
        return (0, 0)
    minute = int(ctx.now.timestamp()) // 60
    return _SHIFTS[minute % len(_SHIFTS)]


def apply_burn_in_shift(canvas: Canvas, ctx: RenderContext) -> None:
    """Shift the finished frame by ``burn_in_offset`` (call last; edges fill black)."""
    dx, dy = burn_in_offset(ctx)
    if (dx, dy) == (0, 0):
        return
    frame = canvas.image.copy()
    canvas.fill((0, 0, 0))
    canvas.image.paste(frame, (dx, dy))
