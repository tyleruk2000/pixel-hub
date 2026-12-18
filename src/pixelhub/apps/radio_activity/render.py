"""Native band occupancy and station tables. No free-text cluster comments are displayed."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime

from pixelhub.providers.radio_activity import Spot
from pixelhub.sdk import (
    Align,
    Canvas,
    Freshness,
    Rect,
    RenderContext,
    RenderProfile,
    draw_data_notice,
    draw_frame,
    draw_notice,
    load_font,
)
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
)
from pixelhub.sdk.screen import CAUTION, LABEL, TEXT, fit_text

SOURCES = {
    "ft8": "PSK Reporter",
    "wspr": "WSPR Live",
    "dx": "G1FEF DXSpider",
    "rbn": "RBN via DXSpider",
}


def _db(s: Spot) -> str:
    return f"{s.snr:+d}" if s.snr is not None else "--"


def _station(s: Spot, *, dx: bool) -> str:
    return s.sender if dx else s.receiver


def _time(s: Spot) -> str:
    return f"{s.at.astimezone(UTC):%H:%M}"


def _khz(s: Spot) -> str:
    return f"{s.frequency_hz / 1000:.1f}"


def _matrix(canvas: Canvas, box: Rect, spots: list[Spot], source: str) -> None:
    tiny = load_font("4x6")
    compact = box.height < 36  # noqa: PLR2004
    dx = source == "dx"
    if compact:
        first = spots[0]
        target = _station(first, dx=dx)
        top = f"{source.upper()}  {first.band or '--'}".upper()
        bottom = f"{_khz(first)} kHz" if dx else f"{_db(first)} dB  {_time(first)}Z"
        for row, text, tone in zip(
            box.rows(3), (top, target, bottom), (LABEL, CAUTION, TEXT), strict=True
        ):
            font = load_font("5x8") if row.y == box.y + 8 else tiny
            canvas.text(
                canvas.width // 2,
                row.y,
                fit_text(text, font, row.width),
                font,
                tone,
                align=Align.CENTER,
            )
        return
    font = load_font("5x8")
    for row, s in zip(box.rows(5), spots[:5], strict=False):
        final = _khz(s) if dx else f"{_db(s)}dB"
        canvas.text(row.x, row.y, _time(s), tiny, LABEL)
        canvas.text(row.x + 23, row.y, fit_text(_station(s, dx=dx), font, 42), font, TEXT)
        canvas.text(row.x + 67, row.y, s.band or "--", tiny, CAUTION)
        canvas.text(row.right, row.y, fit_text(final, tiny, 36), tiny, TEXT, align=Align.RIGHT)


def _bands(canvas: Canvas, style: Style, box: Rect, spots: list[Spot]) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    size = m.label_for(style)
    bands = Counter(r.band or "--" for r in spots).most_common(5)
    canvas.rect(box.x, box.y, box.width, box.height, style.panel, filled=True)
    canvas.rect(box.x, box.y, box.width, box.height, style.border)
    inside = box.inset(m.gap, m.gap)
    title = f"{len(spots)} {'spot' if len(spots) == 1 else 'spots'} · last hour"
    draw_fitted(
        canvas,
        style,
        inside.x,
        inside.y + cap(m.em),
        title,
        width=inside.width,
        size=m.em,
        weight="semibold",
    )
    top = inside.y + m.em + m.gap
    chart = Rect(inside.x, top, inside.width, inside.bottom - top)
    for row, (band, n) in zip(chart.rows(len(bands)), bands, strict=True):
        left, bar, right = row.columns([size * 3, 0, size * 2], m.gap // 2)
        mid = row.y + row.height // 2
        draw_fitted(canvas, style, left.x, mid + cap(size) // 2, band, width=left.width, size=size)
        height = max(2, min(size, row.height // 3))
        canvas.rect(
            bar.x, mid - height // 2, bar.width, height, style.border, filled=not style.eink
        )
        canvas.rect(
            bar.x,
            mid - height // 2,
            max(1, round(bar.width * n / bands[0][1])),
            height,
            style.accent,
            filled=True,
        )
        draw_fitted(
            canvas,
            style,
            right.right,
            mid + cap(size) // 2,
            str(n),
            width=right.width,
            size=size,
            weight="semibold",
            align=Align.RIGHT,
        )


def _table(canvas: Canvas, style: Style, box: Rect, spots: list[Spot], *, dx: bool) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    size = m.label_for(style)
    n = min(7, max(1, (box.height - size - m.gap) // (size * 2)))
    rows = box.rows(n + 1)
    narrow = box.width < 19 * size
    skimmer = spots[0].skimmer
    headings = ["UTC", "DX" if dx else "HEARD BY", "kHz" if dx else "dB"]
    if not narrow:
        headings[2:2] = ["BY" if dx else "MODE" if skimmer else "GRID", "MODE" if dx else "BAND"]
    elif not dx:
        headings.insert(2, "BAND")
    for i, row in enumerate(rows[: len(spots) + 1]):
        columns = row.columns(
            [
                round(size * 3),
                0,
                *([size * 4] if not narrow else []),
                *([size * 3] if not narrow or not dx else []),
                round(size * (4.7 if dx else 2.7)),
            ],
            m.gap // 2,
        )
        values = headings
        if i:
            s = spots[i - 1]
            values = [_time(s), _station(s, dx=dx), _khz(s) if dx else _db(s)]
            if not narrow:
                values[2:2] = [
                    s.receiver if dx else ((s.mode if skimmer else s.locator) or "--"),
                    (s.mode if dx else s.band) or "--",
                ]
            elif not dx:
                values.insert(2, s.band or "--")
        for j, (column, text) in enumerate(zip(columns, values, strict=True)):
            right = j == len(columns) - 1
            y = column.y + column.height // 2 + cap(size) // 2
            draw_fitted(
                canvas,
                style,
                column.right if right else column.x,
                y,
                text,
                width=column.width,
                size=size,
                weight="semibold" if i and j == 1 else "regular",
                color=style.muted if i == 0 else style.text,
                align=Align.RIGHT if right else Align.LEFT,
            )
        if i < len(rows) - 1:
            canvas.hline(row.x, row.bottom, row.width, style.border)


def draw_activity(
    canvas: Canvas,
    ctx: RenderContext,
    source: str,
    spots: list[Spot],
    data: Freshness,
    *,
    fetched: datetime | None,
    needs_call: bool,
) -> None:
    dx = source == "dx"
    kind = "REPORTED" if dx else "MEASURED"
    title = f"{source.upper()} · {kind}"
    attribution = SOURCES[source]
    target = spots[0].sender if spots and not dx else ""
    if ctx.profile is RenderProfile.MATRIX:
        compact = canvas.width < 96  # noqa: PLR2004
        body = draw_frame(
            canvas,
            ctx,
            title=kind if compact else title,
            context=target,
            footer=attribution,
            data=data,
        )
        if needs_call:
            draw_notice(canvas, body, "SET CALLSIGN")
        elif not data.has_data:
            draw_data_notice(canvas, body, data)
        elif not spots:
            draw_notice(canvas, body, "NO SPOTS", ["LAST HOUR"])
        else:
            _matrix(canvas, body, spots, source)
        return
    style = style_for(ctx)
    if canvas.height > canvas.width:
        title = f"{source.upper()} {kind}"
        if source in {"dx", "rbn"}:
            attribution = "G1FEF"
    body = draw_page(
        canvas,
        ctx,
        style,
        title=title,
        context=target,
        footer=attribution,
        data=data,
        updated=fetched,
    )
    if needs_call:
        draw_page_notice(canvas, style, body, "Set your callsign", ["Open Radio activity settings"])
    elif not data.has_data:
        draw_page_data_notice(canvas, style, body, data)
    elif not spots:
        draw_page_notice(canvas, style, body, "No spots in the last hour")
    else:
        m = Metrics.of(canvas.width, canvas.height)
        bars, table = (
            body.rows(2, m.margin)
            if m.tall
            else body.columns([round(body.width * 0.35), 0], m.margin)
        )
        _bands(canvas, style, bars, spots)
        _table(canvas, style, table, spots, dx=dx)
    apply_burn_in_shift(canvas, ctx)
