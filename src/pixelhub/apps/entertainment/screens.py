"""Compact LED readouts, native telemetry gauges and progress panels."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pixelhub.apps.entertainment.model import Gaming, Media, Pc, Reading
from pixelhub.sdk import (
    Align,
    Canvas,
    Rect,
    RenderContext,
    RenderProfile,
    draw_data_notice,
    draw_frame,
    draw_notice,
    load_font,
)
from pixelhub.sdk.charts import gauge
from pixelhub.sdk.hires import Style, cap, draw_fitted, style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
)
from pixelhub.sdk.panels import stack
from pixelhub.sdk.screen import ACCENT, CAUTION, FAINT, LABEL, TEXT, fit_text
from pixelhub.sdk.vector import Pen

if TYPE_CHECKING:
    from pixelhub.apps.entertainment import View
    from pixelhub.sdk import RGB


@dataclass(frozen=True, slots=True)
class Card:
    headline: str
    details: tuple[str, ...]
    footer: str
    progress: float | None = None


def _duration(seconds: float | None) -> str:
    if seconds is None:
        return "--"
    minutes, s = divmod(int(seconds), 60)
    return f"{minutes}:{s:02}"


def _number(value: float | None, unit: str = "") -> str:
    return f"{value:.0f}{unit}" if value is not None else "--"


def _card(reading: Reading) -> Card:
    if isinstance(reading, Gaming):
        hours = f"{reading.minutes / 60:.1f} h" if reading.minutes is not None else "--"
        count = f"{_number(reading.unlocked)}/{_number(reading.achievements)}"
        progress = (
            reading.unlocked / reading.achievements
            if reading.achievements and reading.unlocked is not None
            else None
        )
        return Card(
            reading.game or "--",
            (f"{hours} played", f"{count} earned"),
            f"{_number(reading.friends_online)} friends online",
            progress,
        )
    if isinstance(reading, Media):
        if reading.status == "latest":
            return Card(
                reading.recent[0] if reading.recent else "No new items",
                tuple(reading.recent[1:]),
                "Recently added",
            )
        if reading.status == "idle":
            return Card("No playback", (), "Waiting for a session")
        pos = reading.position_s
        total = reading.duration_s
        progress = min(1.0, pos / total) if pos is not None and total else None
        timing = f"{_duration(pos)} / {_duration(total)}"
        return Card(
            reading.title or "--",
            (reading.series, timing) if reading.series else (timing,),
            _duration(max(0, total - pos)) + " left" if total and pos is not None else "-- left",
            progress,
        )
    return Card("--", (), "")


def _meters(pc: Pc) -> list[tuple[str, float | None, str]]:
    meters = [("CPU", pc.cpu_percent, _number(pc.cpu_c, "°C")), ("RAM", pc.memory_percent, "")]
    if pc.disk_percent is not None:
        meters.append(("Disk", pc.disk_percent, ""))
    if pc.gpu_percent is not None or pc.gpu_c is not None:
        meters.insert(1, ("GPU", pc.gpu_percent, _number(pc.gpu_c, "°C")))
    return meters


def _bar(canvas: Canvas, rect: Rect, fraction: float | None, color: RGB, track: RGB) -> None:
    if fraction is None:
        return
    canvas.hline(rect.x, rect.y + rect.height // 2, rect.width, track)
    width = round(rect.width * fraction)
    if width:
        canvas.rect(rect.x, rect.y, width, rect.height, color, filled=True)


def _matrix_pc(canvas: Canvas, body: Rect, pc: Pc) -> None:
    meters = _meters(pc)
    font = load_font("4x6")
    for box, (name, level, detail) in zip(body.rows(len(meters)), meters, strict=True):
        y = box.y + (box.height - font.line_height) // 2
        label = f"{name.upper()} {_number(level, '%')}"
        canvas.text(box.x, y, label, font, TEXT)
        if detail:
            canvas.text(box.right, y, detail, font, CAUTION, align=Align.RIGHT)
        if level is not None:
            _bar(canvas, Rect(box.x + 36, y + 1, box.width - 58, 3), level / 100, ACCENT, FAINT)


def _matrix(canvas: Canvas, ctx: RenderContext, name: str, view: View, card: Card) -> None:
    r = view.reading
    compact = canvas.width < 96  # noqa: PLR2004
    title = name.replace(" centre", "").replace(" telemetry", "").upper()
    context = ""
    footer = card.footer
    if isinstance(r, Pc):
        context = _number(r.fps, " FPS") if r.fps is not None else ""
        footer = "System load"
        if compact and context:
            title = context
            context = ""
    elif isinstance(r, (Gaming, Media)):
        context = r.status.upper() if r.status != "unknown" else ""
        if compact and context:
            title, context = context, ""
    body = draw_frame(
        canvas, ctx, title=title, context=context, footer=footer.upper(), data=view.freshness
    )
    if view.notice:
        draw_notice(canvas, body, view.notice.upper())
    elif not draw_data_notice(canvas, body, view.freshness):
        if isinstance(r, Pc):
            _matrix_pc(canvas, body, r)
            return
        lines = (card.headline, *card.details)
        space = Rect(
            body.x, body.y, body.width, body.height - (3 if card.progress is not None else 0)
        )
        for i, (box, text) in enumerate(zip(space.rows(len(lines)), lines, strict=True)):
            font = load_font("6x10" if i == 0 and box.height >= 10 and not compact else "4x6")  # noqa: PLR2004
            shown = fit_text(text.upper(), font, box.width)
            if len(shown) < len(text):
                shown = fit_text(shown, font, box.width - font.text_width("..")) + ".."
            canvas.text(
                box.x,
                box.y + (box.height - font.line_height) // 2,
                shown,
                font,
                TEXT if i == 0 else LABEL,
            )
        _bar(canvas, Rect(body.x, body.bottom - 3, body.width, 3), card.progress, CAUTION, FAINT)


def _text(
    canvas: Canvas,
    style: Style,
    box: Rect,
    text: str,
    color: RGB,
    *,
    large: bool = False,
    center: bool = False,
) -> None:
    size = max(13, min(int(box.height * 0.72), box.width // (3 if large else 6)))
    draw_fitted(
        canvas,
        style,
        box.x + (box.width // 2 if center else 0),
        box.y + (box.height + cap(size)) // 2,
        text,
        size=size,
        width=box.width,
        color=color,
        weight="semibold" if large else "regular",
        align=Align.CENTER if center else Align.LEFT,
    )


def _pc(canvas: Canvas, style: Style, body: Rect, pc: Pc) -> None:
    meters = _meters(pc)
    wide = body.width >= body.height
    for cell, (label, level, detail) in zip(
        stack(body, [1.0] * len(meters), vertical=not wide), meters, strict=True
    ):
        radius = min(cell.width * 0.365, cell.height * 0.33)
        cx = cell.x + cell.width // 2
        cy = cell.y + cell.height // 2
        gauge(
            canvas,
            style,
            cx,
            cy,
            radius,
            fraction=level / 100 if level is not None else None,
            color=style.accent if label == "GPU" else style.good,
        )
        size = int(radius)
        inner = Rect(cx - size, cy - size // 2, size * 2, size)
        _text(canvas, style, inner, _number(level, "%"), style.text, large=True, center=True)
        _text(
            canvas,
            style,
            Rect(cell.x, cy + size // 2, cell.width, size // 2),
            label,
            style.muted,
            center=True,
        )
        if detail:
            _text(
                canvas,
                style,
                Rect(cell.x, cy + size, cell.width, size // 2),
                detail,
                style.text,
                center=True,
            )


def _film(canvas: Canvas, style: Style, box: Rect, progress: float, *, paused: bool) -> None:
    """A film strip with the playhead at the last reported position."""
    w = min(box.width, box.height * 4 // 3)
    h = w * 2 // 3
    x = box.x + (box.width - w) // 2
    y = box.y + (box.height - h) // 2
    cx, cy = x + w // 2, y + h // 2
    unit = max(1, w // 22)
    with Pen(canvas, style, box) as pen:
        pen.rect(Rect(x, y, w, h), fill=style.panel, outline=style.muted, width=2, radius=unit)
        for row in (y + unit, y + h - unit * 2):
            for i in range(10):
                pen.rect(
                    Rect(x + unit + i * (w - 2 * unit) // 10, row, unit, unit), fill=style.muted
                )
        if paused:
            for left in (cx - unit * 2, cx + unit):
                pen.rect(Rect(left, cy - 3 * unit, unit, 6 * unit), fill=style.accent)
        else:
            pen.polygon(
                [
                    (cx - 2 * unit, cy - 3 * unit),
                    (cx + 3 * unit, cy),
                    (cx - 2 * unit, cy + 3 * unit),
                ],
                fill=style.accent,
            )
    _bar(canvas, Rect(x, y + h + unit, w, unit), progress, style.accent, style.muted)


def _feature(canvas: Canvas, style: Style, body: Rect, card: Card, r: Reading) -> None:
    wide = body.width >= body.height
    if card.progress is not None and isinstance(r, Media):
        art, body = stack(body, [1.0, 1.65], vertical=not wide, gap=8)
        _film(canvas, style, art, card.progress, paused=r.status == "paused")
    elif card.progress is not None:
        art, body = stack(body, [1.0, 1.65], vertical=not wide, gap=6)
        radius = min(art.width, art.height) * 0.39
        gauge(
            canvas,
            style,
            art.x + art.width // 2,
            art.y + art.height // 2,
            radius,
            fraction=card.progress,
            color=style.good,
            sweep=320,
        )
        _text(
            canvas,
            style,
            art.inset(art.width // 5, art.height // 3),
            f"{card.progress:.0%}",
            style.text,
            large=True,
            center=True,
        )
    lines = (card.headline, *card.details, card.footer)
    heights = [1.6, *([1.0] * (len(lines) - 1))]
    for i, (cell, text) in enumerate(zip(stack(body, heights), lines, strict=True)):
        color = style.text if i == 0 else style.accent if i == len(lines) - 1 else style.muted
        _text(canvas, style, cell, text, color, large=i == 0)


def draw(canvas: Canvas, ctx: RenderContext, name: str, source: str, view: View) -> None:
    r = view.reading
    card = _card(r) if r else Card("", (), "")
    if ctx.profile == RenderProfile.MATRIX:
        _matrix(canvas, ctx, name, view, card)
        return
    style = style_for(ctx)
    context = ""
    if isinstance(r, Pc) and r.fps is not None:
        context = _number(r.fps, " FPS")
    elif isinstance(r, (Gaming, Media)) and r.status != "unknown":
        context = r.status.title()
    body = draw_page(
        canvas,
        ctx,
        style,
        title=name,
        context=context,
        footer=source,
        updated=view.updated,
        data=view.freshness,
    )
    if view.notice:
        draw_page_notice(canvas, style, body, view.notice)
    elif not draw_page_data_notice(canvas, style, body, view.freshness) and r:
        if isinstance(r, Pc):
            _pc(canvas, style, body, r)
        else:
            _feature(canvas, style, body, card, r)
    apply_burn_in_shift(canvas, ctx)
