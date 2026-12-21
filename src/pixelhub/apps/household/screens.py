"""Responsive checklist, calendar and spending views."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from pixelhub.apps.native import lettering
from pixelhub.sdk import (
    RGB,
    Align,
    Canvas,
    Rect,
    RenderContext,
    RenderProfile,
    draw_frame,
    draw_notice,
    load_font,
)
from pixelhub.sdk.hires import Metrics, Style, style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page, draw_page_notice
from pixelhub.sdk.panels import HCell, HCol, big_number, panel, stack, table, value_tile
from pixelhub.sdk.screen import ALERT, CAUTION, GOOD, LABEL, TEXT, fit_text, largest_font
from pixelhub.sdk.widgets import draw_progress

_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


@dataclass(frozen=True, slots=True)
class Collection:
    name: str
    day: date
    days: int

    @property
    def when(self) -> str:
        if self.days == 0:
            return "Today"
        if self.days == 1:
            return "Tomorrow"
        return f"In {self.days} days"

    @property
    def stamp(self) -> str:
        return f"{_DAYS[self.day.weekday()]} {self.day.day} {_MONTHS[self.day.month - 1]}"


def _empty(canvas: Canvas, ctx: RenderContext, title: str, instruction: str) -> None:
    if ctx.profile is RenderProfile.MATRIX:
        body = draw_frame(canvas, ctx, title=title.upper())
        draw_notice(canvas, body, instruction.upper(), ["APP SETTINGS"])
    else:
        style = style_for(ctx)
        body = draw_page(canvas, ctx, style, title=title)
        draw_page_notice(canvas, style, body, instruction, ["Open the Household settings"])
        apply_burn_in_shift(canvas, ctx)


def _line(canvas: Canvas, box: Rect, text: str, ink: RGB, *, large: bool = False) -> None:
    names = ("9x18B", "7x13B", "6x10", "5x8", "4x6") if large else ("5x8", "4x6")
    choices = [name for name in names if load_font(name).line_height <= box.height]
    font = largest_font(text, box.width, choices or ["4x6"])
    canvas.text(
        box.x + box.width // 2,
        box.y + (box.height - font.line_height) // 2,
        fit_text(text, font, box.width),
        font,
        ink,
        align=Align.CENTER,
    )


def _bar(canvas: Canvas, style: Style, box: Rect, fraction: float, color: RGB) -> None:
    canvas.rect(box.x, box.y, box.width, box.height, style.border, filled=not style.eink)
    length = min(box.width, round(box.width * fraction))
    if length:
        canvas.rect(box.x, box.y, length, box.height, color, filled=True)


def shopping(
    canvas: Canvas, ctx: RenderContext, items: list[str], index: int, checked: set[str]
) -> None:
    if not items:
        _empty(canvas, ctx, "Shopping", "Add items")
        return
    done = items[index] in checked
    remaining = len(items) - len(checked)
    position = f"{index + 1}/{len(items)}"
    status = "All done" if not remaining else ("In basket" if done else "To buy")
    if ctx.profile is RenderProfile.MATRIX:
        body = draw_frame(
            canvas,
            ctx,
            title="SHOPPING",
            context=position,
            footer=f"{remaining} LEFT" if remaining else "ALL DONE",
            rule=GOOD if done else CAUTION,
        )
        item, caption, bar = stack(body, [1.7, 1.0, 2], gap=1)
        _line(canvas, item, items[index].upper(), TEXT, large=True)
        _line(canvas, caption, status.upper(), GOOD if done else CAUTION)
        draw_progress(canvas, bar, len(checked) / len(items), GOOD)
        return
    style = style_for(ctx)
    m = Metrics.of(canvas.width, canvas.height)
    body = draw_page(
        canvas, ctx, style, title="Shopping", context=f"{remaining} left", footer=f"Item {position}"
    )
    focus, listing = stack(body, [1.0, 1.4], gap=m.gap * 2, vertical=body.height > body.width)
    inner = panel(canvas, style, focus, title=status)
    item, bar = stack(inner, [1.0, m.gap], gap=m.gap)
    lettering(canvas, style, item, [items[index]], limit=m.em * 3)
    _bar(canvas, style, bar, len(checked) / len(items), style.good)
    _checklist(canvas, style, listing, items, index=index, checked=checked)
    apply_burn_in_shift(canvas, ctx)


def _checklist(
    canvas: Canvas, style: Style, listing: Rect, items: list[str], *, index: int, checked: set[str]
) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    size = max(m.label_for(style), min(listing.width // 10, round(1.4 * m.em), listing.height // 9))
    height = round(size * 1.75)
    count = max(1, listing.height // height)
    first = index // count * count
    rows: list[list[str | HCell]] = []
    for i, item in enumerate(items[first : first + count], start=first):
        rows.append(
            [
                HCell(">" if i == index else "", "caution"),
                HCell(item, "struck" if item in checked else "strong"),
                HCell("Done" if item in checked else "", "good"),
            ]
        )
    table(
        canvas,
        style,
        listing,
        [HCol(size), HCol(1.0), HCol(3 * size, Align.RIGHT)],
        rows,
        size=size,
        row_height=height,
    )


def bins(canvas: Canvas, ctx: RenderContext, entries: list[Collection]) -> None:
    if not entries:
        _empty(canvas, ctx, "Bin collection", "Set a bin date")
        return
    first = entries[0]
    if ctx.profile is RenderProfile.MATRIX:
        extra = entries[-1] if len(entries) > 1 else None
        font = load_font("4x6")
        footer = f"{first.stamp} {first.day.year}"
        if extra:
            room = canvas.width - 4 - font.text_width(extra.stamp) - 8
            footer = f"{fit_text(extra.name.upper(), font, room)}  {extra.stamp}"
        body = draw_frame(
            canvas,
            ctx,
            title="BINS",
            context=first.stamp.upper(),
            footer=footer.upper(),
            rule=CAUTION if first.days <= 1 else GOOD,
        )
        if extra and extra.day == first.day and body.height < 3 * load_font("6x10").line_height:
            for row, label in zip(body.rows(3), (first.name, extra.name, first.when), strict=True):
                _line(canvas, row, label.upper(), TEXT if row.bottom < body.bottom else CAUTION)
            return
        name, day = body.rows(2)
        _line(canvas, name, first.name.upper(), TEXT, large=True)
        _line(canvas, day, first.when.upper(), CAUTION if first.days <= 1 else GOOD, large=True)
        return
    style = style_for(ctx)
    m = Metrics.of(canvas.width, canvas.height)
    body = draw_page(
        canvas, ctx, style, title="Bin collection", context="Next pickup", footer="Local schedule"
    )
    slots = stack(body, [1.0] * len(entries), gap=m.gap * 2, vertical=body.height > body.width)
    for entry, slot in zip(entries, slots, strict=True):
        inner = panel(canvas, style, slot)
        name, when, day = stack(inner, [1.1, 1.8, 1.0], gap=m.gap // 2)
        lettering(canvas, style, name, [entry.name], limit=m.em * 2)
        lettering(
            canvas,
            style,
            when,
            [entry.when],
            limit=m.em * 4,
            color=style.caution if entry.days <= 1 else style.good,
        )
        lettering(
            canvas,
            style,
            day,
            [f"{entry.stamp} {entry.day.year}"],
            limit=m.em * 2,
            color=style.muted,
        )
    apply_burn_in_shift(canvas, ctx)


def budget(
    canvas: Canvas,
    ctx: RenderContext,
    limit: float | None,
    spent: float | None,
    balance: float | None,
    *,
    currency: str,
) -> None:
    if limit is None or spent is None or balance is None:
        _empty(canvas, ctx, "Budget", "Set a limit" if limit is None else "Enter spending")
        return
    fraction = spent / limit
    caption = "Over budget" if balance < 0 else "Remaining"
    value = f"{abs(balance):.2f}"
    if ctx.profile is RenderProfile.MATRIX:
        font = load_font("4x6")
        ink = ALERT if balance < 0 else GOOD
        footer = f"SPENT {spent:.2f}"
        body = draw_frame(
            canvas,
            ctx,
            title="BUDGET",
            context=currency,
            rule=ink,
            footer=footer if font.text_width(footer) <= canvas.width - 4 else f"USE {spent:.2f}",
        )
        label, amount, bar = stack(body, [1.0, 2.2, 2], gap=1)
        _line(canvas, label, caption.upper(), LABEL)
        _line(canvas, amount, value, ink, large=True)
        draw_progress(canvas, bar, fraction, ink)
        return
    style = style_for(ctx)
    m = Metrics.of(canvas.width, canvas.height)
    body = draw_page(canvas, ctx, style, title="Budget", context=currency, footer="Manual amounts")
    tall = body.height > body.width
    hero, detail = stack(body, [1.35, 1.0], gap=m.gap * 2, vertical=tall)
    inner = panel(canvas, style, hero, title=caption)
    amount, bar = stack(inner, [1.0, m.gap], gap=m.gap)
    tone = style.alert if balance < 0 else style.good
    big_number(canvas, style, amount, value, max_size=m.em * 5, color=tone)
    _bar(canvas, style, bar, fraction, tone)
    current, total = stack(detail, [1.0, 1.0], gap=m.gap, vertical=True)
    value_tile(canvas, style, current, "Spent", f"{spent:.2f}")
    value_tile(canvas, style, total, "Limit", f"{limit:.2f}")
    apply_burn_in_shift(canvas, ctx)
