"""Reported location on a regional map. Progress is only drawn when supplied."""

from __future__ import annotations

from pixelhub.apps.native import lettering
from pixelhub.sdk import (
    Canvas,
    Freshness,
    PixelArt,
    Rect,
    RenderContext,
    RenderProfile,
    draw_data_notice,
    draw_frame,
    draw_notice,
    load_font,
)
from pixelhub.sdk.hires import Metrics, Style, style_for
from pixelhub.sdk.maplayer import draw_basemap, draw_places
from pixelhub.sdk.mapping import fit_equirect
from pixelhub.sdk.page import clock_text, draw_page, draw_page_data_notice, draw_page_notice
from pixelhub.sdk.panels import stack
from pixelhub.sdk.screen import CAUTION, GOOD, LABEL, TEXT, fit_text, largest_font
from pixelhub.sdk.vector import Pen

from .reports import Mode, Point, Report

PICTURES = {
    "road": ("..#####..", ".#..#..#.", "#########", "#.#...#.#", "#########", ".##...##."),
    "train": (".#######.", ".#.....#.", ".#######.", ".##...##.", ".#######.", ".#.....#."),
    "ship": ("....#....", "...###...", "..#...#..", "#########", ".#######.", "..#####.."),
    "flight": ("...#.....", "...##....", "########.", ".########", "...##....", "...#....."),
}
COMPACT = 42


def _route(report: Report) -> str:
    if report.origin or report.destination:
        return f"{report.origin or '--'} > {report.destination or '--'}"
    if report.position:
        lat, lon = report.position
        return f"{lat:.2f}, {lon:.2f}"
    return ""


def _progress(report: Report, ctx: RenderContext) -> str:
    words = []
    if report.progress is not None:
        words.append(f"{report.progress:g}%")
    if report.eta:
        local = ctx.preferences.localize(report.eta)
        day = f"{local:%d/%m} " if ctx.preferences.localize(ctx.now).date() != local.date() else ""
        words.append(f"EST {day}{clock_text(report.eta, ctx)}")
    return "  ".join(words)


def _led(canvas: Canvas, ctx: RenderContext, box: Rect, mode: Mode, report: Report) -> None:
    compact = canvas.height < COMPACT
    font = load_font("4x6" if compact else "6x10")
    small = load_font("4x6" if compact else "5x8")
    route = _route(report) or report.detail
    if compact:
        route = route.replace(" > ", ">")
    route_font = (
        largest_font(route.upper(), box.width, ("6x10", "5x8", "4x6")) if not compact else font
    )
    if route_font.text_width(route.upper()) > box.width and report.destination:
        route = "> " + report.destination
    canvas.text(box.x, box.y, fit_text(route.upper(), route_font, box.width), route_font, TEXT)
    y = box.y + font.line_height + 1
    scale = 1 if compact else 2
    PixelArt.mono(PICTURES[mode], CAUTION).draw(canvas, box.x, y, scale)
    left = box.x + 10 * scale
    canvas.text(left, y, fit_text(report.status.upper(), font, box.right - left), font, GOOD)
    if report.progress is not None:
        width = round(box.width * report.progress / 100)
        canvas.hline(box.x, box.bottom - 2, box.width, LABEL)
        if width:
            canvas.hline(box.x, box.bottom - 2, width, GOOD)
    detail = _progress(report, ctx) or report.detail
    if report.eta and small.text_width(detail.upper()) > box.width:
        eta = ctx.preferences.localize(report.eta)
        detail = f"EST {eta:%d/%m %H:%M}"
    canvas.text(
        box.x,
        box.bottom - small.line_height - 4,
        fit_text(detail.upper(), small, box.width),
        small,
        CAUTION,
    )


def _locate(canvas: Canvas, style: Style, rect: Rect, point: Point) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    view = fit_equirect([point], rect, pad=0, min_span=5)
    draw_basemap(canvas, style, rect, view, scale="50m")
    x, y = view.xy(*point)
    r = m.em // 2
    draw_places(
        canvas,
        style,
        rect,
        view,
        size=m.label_for(style),
        limit=4,
        scale="50m",
        obstacles=[Rect(round(x) - 2 * r, round(y) - 2 * r, 4 * r, 4 * r)],
    )
    with Pen(canvas, style, rect) as pen:
        pen.circle(x, y, r * 1.5, outline=style.accent, width=2)
        pen.circle(x, y, r, fill=style.background)
        pen.circle(x, y, r * 0.6, fill=style.accent)


def _native(canvas: Canvas, style: Style, ctx: RenderContext, box: Rect, report: Report) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    detail = box
    if report.position:
        chart, detail = stack(box, [1.0, 1.2], gap=m.gap, vertical=m.tall)
        _locate(canvas, style, chart, report.position)
    if report.progress is not None:
        bar = detail.inset(m.gap, m.gap)
        canvas.hline(bar.x, bar.bottom, bar.width, style.muted)
        canvas.rect(
            bar.x,
            bar.bottom - 2,
            round(bar.width * report.progress / 100),
            4,
            style.accent,
            filled=True,
        )
        detail = Rect(detail.x, detail.y, detail.width, detail.height - m.gap * 2)
    fields = [
        (_route(report), 2.0),
        (report.status, 3.0),
        (_progress(report, ctx), 1.8),
        (report.detail, 1.2),
    ]
    shown = [(text, size) for text, size in fields if text]
    rows = stack(detail, [size for _, size in shown], gap=2)
    for row, (text, size) in zip(rows, shown, strict=True):
        lettering(
            canvas,
            style,
            row,
            [text],
            limit=round(m.em * size),
            color=style.accent if text == report.status else style.text,
        )


def draw(
    canvas: Canvas,
    ctx: RenderContext,
    mode: Mode,
    report: Report | None,
    data: Freshness,
    *,
    notice: str,
    source: str,
) -> None:
    title = report.id if report else "Journey"
    if ctx.profile == RenderProfile.MATRIX:
        box = draw_frame(
            canvas,
            ctx,
            title=title.upper(),
            context=mode.upper(),
            footer=(report.detail.upper() if _progress(report, ctx) else source.upper())
            if report
            else "",
            data=data,
        )
        if notice:
            draw_notice(canvas, box, notice.upper(), ["JOURNEY SETTINGS"])
        elif report:
            _led(canvas, ctx, box, mode, report)
        else:
            draw_data_notice(canvas, box, data)
    else:
        style = style_for(ctx)
        box = draw_page(
            canvas,
            ctx,
            style,
            title=title,
            context=mode.title(),
            footer=source,
            data=data,
            updated=report.observed_at if report else None,
        )
        if notice:
            draw_page_notice(canvas, style, box, notice, ["Journey tracker"])
        elif report:
            _native(canvas, style, ctx, box, report)
        else:
            draw_page_data_notice(canvas, style, box, data)
