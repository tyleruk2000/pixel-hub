"""Market instruments use explicit reporting periods and never imply live trading."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from pixelhub.providers.markets import Quote
from pixelhub.sdk import (
    Align,
    Canvas,
    DataState,
    Freshness,
    Rect,
    RenderContext,
    RenderProfile,
    draw_data_notice,
    draw_frame,
    draw_notice,
    frame_layout,
    load_font,
)
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, draw_text, fit_size, style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
)
from pixelhub.sdk.screen import (
    CAUTION,
    LABEL,
    TEXT,
    WIDE_MARGIN_MIN_WIDTH,
    fit_text,
    largest_font,
)


@dataclass(frozen=True, slots=True)
class Display:
    view: str
    currency: str
    exchange: str
    source: str
    credential: str | None
    rows: tuple[Quote, ...]
    opened: bool | None
    remaining: int | None

    def title(self, *, compact: bool) -> str:
        titles = {
            "fx": (f"ECB {self.currency} REF", f"1 {self.currency} · ECB reference"),
            "crypto": (f"{self.currency} DELAY", f"Crypto · {self.currency} delayed"),
            "stock": ("STOCK EOD", "Stock · end of day"),
            "index": ("INDEX WEEK", "Index · weekly close"),
            "exchange": (f"{self.exchange} EST", f"{self.exchange} · estimated"),
        }
        return titles[self.view][0 if compact else 1]

    def session(self) -> tuple[str, str]:
        if self.opened is None or self.remaining is None:
            return "Next change", "--"
        hours, minutes = divmod(math.ceil(self.remaining / 60), 60)
        return ("Closes in" if self.opened else "Opens in"), f"{hours:02}h {minutes:02}m"


def _price(q: Quote, view: str) -> str:
    if q.value is None:
        return "--"
    if view == "fx" or (q.value and abs(q.value) < 1):
        return f"{q.value:.6g}"
    return f"{q.value:.2f}" if abs(q.value) < 10_000_000 else f"{q.value:.4g}"  # noqa: PLR2004


def _change(q: Quote) -> str:
    return "--" if q.change_percent is None else f"{q.change_percent:+.2f}%"


def _date(q: Quote, ctx: RenderContext) -> str:
    if isinstance(q.as_of, datetime):
        return ctx.preferences.localize(q.as_of).strftime("%d/%m %H:%M")
    return q.as_of.isoformat() if q.as_of else "--"


def _matrix(canvas: Canvas, ctx: RenderContext, body: Rect, d: Display) -> None:
    compact = (
        frame_layout(canvas.width, canvas.height).compact or canvas.width < WIDE_MARGIN_MIN_WIDTH
    )
    tiny = load_font("4x6")
    if d.view in {"fx", "crypto"}:
        if d.view == "crypto" and compact:
            canvas.text(
                canvas.width // 2, body.bottom - 12, "Powered by", tiny, LABEL, align=Align.CENTER
            )
            canvas.text(
                canvas.width // 2, body.bottom - 6, "CoinGecko", tiny, LABEL, align=Align.CENTER
            )
            body = Rect(body.x, body.y, body.width, body.height - 12)
        for row, q in zip(body.rows(len(d.rows)), d.rows, strict=True):
            price = _price(q, d.view)
            font = tiny if compact else largest_font(price, row.width // 2, ("6x10", "5x8", "4x6"))
            y = row.y + (row.height - font.line_height) // 2
            x = row.right - font.text_width(price)
            canvas.text(row.x, y, fit_text(q.symbol.upper(), font, x - row.x - 2), font, TEXT)
            canvas.text(row.right, y, price, font, CAUTION, align=Align.RIGHT)
        return
    if d.view == "exchange":
        label, value = d.session()
        detail = ""
    else:
        q = d.rows[0]
        label, value = q.symbol, _price(q, d.view)
        detail = _change(q)
        if not compact:
            detail += f"  {_date(q, ctx)}"
    cx = canvas.width // 2
    font = largest_font(
        value, body.width, ("6x10", "5x8", "4x6") if compact else ("10x20", "7x13B", "6x10")
    )
    canvas.text(
        cx, body.y, fit_text(label.upper(), tiny, body.width), tiny, TEXT, align=Align.CENTER
    )
    y = body.y + (body.height - font.line_height) // 2
    canvas.text(cx, y, value, font, CAUTION, align=Align.CENTER)
    canvas.text(cx, body.bottom - 6, detail, tiny, LABEL, align=Align.CENTER)


def _page(canvas: Canvas, ctx: RenderContext, body: Rect, style: Style, d: Display) -> None:
    metrics = Metrics.of(canvas.width, canvas.height)
    tall = body.height > body.width
    label = metrics.label_for(style)
    if d.view == "exchange":
        title, clock = d.session()
        size = fit_size(clock, body.width, max_size=body.height // 2, weight="semibold")
        middle = body.y + body.height // 2
        cx = canvas.width // 2
        draw_text(
            canvas,
            style,
            cx,
            middle - cap(size) // 2 - metrics.gap * 2,
            title,
            size=metrics.em * 2,
            align=Align.CENTER,
        )
        draw_text(
            canvas,
            style,
            cx,
            middle + cap(size) // 2,
            clock,
            size=size,
            align=Align.CENTER,
            weight="semibold",
            color=style.accent,
        )
        return
    for row, q in zip(body.rows(len(d.rows)), d.rows, strict=True):
        price = _price(q, d.view)
        mid = row.y + row.height // 2
        size = fit_size(
            price,
            row.width if tall else row.width // 2,
            max_size=min(round(row.height * 0.55), metrics.em * 5),
            weight="semibold",
        )
        name_size = min(round(size * 0.7), metrics.em * 2)
        if tall:
            baseline = mid + cap(size) // 2
            top = mid - cap(size) // 2 - metrics.gap * 2
            name_width = row.width
            detail_y = baseline + metrics.gap * 2 + cap(label)
        else:
            baseline = mid + cap(size) // 2
            top = mid - metrics.gap // 2
            name_width = row.width // 2 - metrics.gap
            detail_y = mid + metrics.gap + cap(label)
        draw_fitted(
            canvas,
            style,
            row.x,
            top,
            q.symbol.upper(),
            size=name_size,
            width=name_width,
            weight="semibold",
        )
        draw_text(
            canvas,
            style,
            row.right,
            baseline,
            price,
            size=size,
            weight="semibold",
            align=Align.RIGHT,
            color=style.accent,
        )
        detail = _date(q, ctx)
        if d.view != "fx":
            tag = {"stock": "day", "index": "week", "crypto": "24h"}[d.view]
            detail += f"   {tag} {_change(q)}"
        draw_fitted(
            canvas, style, row.x, detail_y, detail, width=name_width, size=label, color=style.muted
        )
        if row.bottom < body.bottom:
            canvas.hline(row.x, row.bottom, row.width, style.border)


def draw_board(
    canvas: Canvas, ctx: RenderContext, d: Display, data: Freshness, fetched: datetime | None
) -> None:
    if ctx.profile is RenderProfile.MATRIX:
        context = ""
        if d.rows and d.view in {"fx", "crypto"} and canvas.width >= WIDE_MARGIN_MIN_WIDTH:
            dates = {_date(q, ctx) for q in d.rows}
            if len(dates) == 1:
                context = dates.pop()
        body = draw_frame(
            canvas, ctx, title=d.title(compact=True), context=context, footer=d.source, data=data
        )
        if d.credential:
            hints = ["IN CREDENTIALS"]
            if canvas.width >= WIDE_MARGIN_MIN_WIDTH:
                hints.insert(0, d.credential.upper())
            draw_notice(canvas, body, "SET KEY", hints)
        elif data.has_data:
            # The shared footer shows age instead of its usual source when stale.
            if (
                d.view == "crypto"
                and data.state == DataState.STALE
                and (
                    not frame_layout(canvas.width, canvas.height).compact
                    and canvas.width >= WIDE_MARGIN_MIN_WIDTH
                )
            ):
                canvas.text(body.x, body.bottom - 7, d.source, load_font("4x6"), LABEL)
                body = Rect(body.x, body.y, body.width, body.height - 8)
            _matrix(canvas, ctx, body, d)
        else:
            draw_data_notice(canvas, body, data)
        return
    style = style_for(ctx)
    tall = canvas.height > canvas.width
    body = draw_page(
        canvas,
        ctx,
        style,
        title=d.title(compact=False),
        footer="" if tall else d.source,
        data=data,
        updated=fetched,
    )
    if d.credential:
        draw_page_notice(canvas, style, body, "Set API credential", [d.credential])
    elif data.has_data:
        if tall:
            size = Metrics.of(canvas.width, canvas.height).label_for(style)
            draw_fitted(
                canvas,
                style,
                canvas.width // 2,
                body.bottom - 2,
                d.source,
                size=size,
                width=body.width,
                color=style.muted,
                align=Align.CENTER,
            )
            body = Rect(body.x, body.y, body.width, body.height - size * 2)
        _page(canvas, ctx, body, style, d)
    else:
        draw_page_data_notice(canvas, style, body, data)
    apply_burn_in_shift(canvas, ctx)
