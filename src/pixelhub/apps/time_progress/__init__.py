"""Elapsed local calendar periods, measured between real instants."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from functools import lru_cache
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.render import Align, Canvas, load_font
from pixelhub.render.color import AMBER
from pixelhub.sdk import (
    AppCategory,
    AppManifest,
    AppPlugin,
    RenderContext,
    RenderProfile,
    TimeZoneName,
    UpdateContext,
)
from pixelhub.sdk.hires import Metrics, Style, cap, draw_text, fit_size, style_for, width_of
from pixelhub.sdk.page import apply_burn_in_shift, draw_page, next_minute
from pixelhub.sdk.screen import FAINT, TEXT, Rect, draw_frame

_FULL_HEIGHT = 56
_FULL_WIDTH = 96


class TimeProgressConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timezone: TimeZoneName | None = Field(
        default=None, description="IANA time zone. Leave empty to follow the system setting."
    )
    week_start: Literal["monday", "sunday"] = Field(
        default="monday", description="First day of the week."
    )

    @field_validator("timezone", mode="before")
    @classmethod
    def _empty_zone_follows_system(cls, value: object) -> object:
        return None if value == "" else value


@dataclass(frozen=True, slots=True)
class _Period:
    name: str
    start: datetime
    end: datetime
    elapsed: int
    total: int

    def percent(self, digits: int) -> str:
        # Never round an unfinished period up to 100%.
        precision = 10**digits
        value = self.elapsed * 100 * precision // self.total
        return f"{value / precision:.{digits}f}%"

    def state(self) -> dict[str, Any]:
        return {
            "start": self.start.isoformat(timespec="minutes"),
            "end": self.end.isoformat(timespec="minutes"),
            "elapsed_seconds": self.elapsed,
            "total_seconds": self.total,
            "percent": 100 * self.elapsed / self.total,
        }


def _periods(now: datetime, zone: tzinfo | None, week_start: str) -> tuple[_Period, ...]:
    local = now.astimezone(zone)

    def boundary(day: date) -> datetime:
        # With no explicit zone, let the OS resolve *each* midnight's local
        # offset. Using local.tzinfo would freeze the current offset across DST.
        return datetime.combine(day, time.min, tzinfo=zone).astimezone(UTC)

    def period(name: str, first: date, after: date) -> _Period:
        start, end = boundary(first), boundary(after)
        elapsed = int((now - start).total_seconds())
        total = int((end - start).total_seconds())
        return _Period(name, start, end, elapsed, total)

    day = local.date()
    week = day - timedelta(days=(day.weekday() + int(week_start == "sunday")) % 7)
    month = day.replace(day=1)
    next_month = (month + timedelta(days=31)).replace(day=1)
    year = month.replace(month=1)
    return (
        period("Day", day, day + timedelta(days=1)),
        period("Week", week, week + timedelta(days=7)),
        period("Month", month, next_month),
        period("Year", year, year.replace(year=day.year + 1)),
    )


def _matrix(
    canvas: Canvas, ctx: RenderContext, local: datetime, periods: tuple[_Period, ...]
) -> None:
    full = canvas.height >= _FULL_HEIGHT and canvas.width >= _FULL_WIDTH
    if full:
        body = draw_frame(
            canvas,
            ctx,
            title="TIME PROGRESS",
            context=local.strftime("%H:%M"),
            rule=AMBER,
            footer=local.date().isoformat(),
        )
    else:
        body = Rect(1, 0, canvas.width - 2, canvas.height)
    font = load_font("5x8" if full else "4x6")
    x = body.x + font.text_width("MONTH") + 3
    width = body.right - font.text_width("99%") - 3 - x
    for p, row in zip(periods, body.rows(len(periods)), strict=True):
        y = row.y + (row.height - font.line_height) // 2
        canvas.text(row.x, y, p.name.upper(), font, TEXT)
        canvas.text(row.right, y, p.percent(0), font, AMBER, align=Align.RIGHT)
        height = 4 if full else 3
        bar_y = row.y + (row.height - height) // 2
        canvas.rect(x, bar_y, width, height, FAINT, filled=True)
        canvas.rect(x, bar_y, width * p.elapsed // p.total, height, AMBER, filled=True)


def _meter(canvas: Canvas, style: Style, bar: Rect, period: _Period) -> None:
    x, y, width, height = bar.x, bar.y, bar.width, bar.height
    canvas.rect(x, y, width, height, style.border, filled=not style.eink)
    fill = width * period.elapsed // period.total
    canvas.rect(x, y, fill, height, style.accent, filled=True)
    for i in range(1, 10):
        marker = width * i // 10
        color = style.background if marker < fill or not style.eink else style.text
        canvas.vline(x + marker, y + 1, height - 2, color)


def _page(
    canvas: Canvas, ctx: RenderContext, local: datetime, periods: tuple[_Period, ...]
) -> None:
    style = style_for(ctx)
    metrics = Metrics.of(canvas.width, canvas.height)
    body = draw_page(
        canvas,
        ctx,
        style,
        title="Time progress",
        context=local.date().isoformat(),
        footer=local.tzname() or "--",
    )
    stacked = body.height > body.width
    rows = body.rows(len(periods))
    size = fit_size(
        "99.9%",
        body.width // (2 if stacked else 4),
        max_size=max(metrics.label_for(style), min(round(rows[0].height * 0.6), metrics.em * 3)),
        weight="semibold",
    )
    label = max(metrics.label_for(style), round(size * 0.7))
    gap = metrics.gap
    left = body.x + width_of("MONTH", label, "semibold") + gap * 2
    right = body.right - width_of("99.9%", size, "semibold") - gap * 2
    for p, row in zip(periods, rows, strict=True):
        middle = row.y + row.height // 2
        if stacked:
            baseline = middle
            bar = Rect(row.x, baseline + gap * 2, row.width, metrics.em)
        else:
            baseline = middle + cap(size) // 2
            bar = Rect(left, middle - metrics.em // 2, right - left, metrics.em)
        draw_text(canvas, style, row.x, baseline, p.name.upper(), size=label, weight="semibold")
        draw_text(
            canvas,
            style,
            row.right,
            baseline,
            p.percent(1),
            size=size,
            weight="semibold",
            align=Align.RIGHT,
            color=style.accent,
        )
        _meter(canvas, style, bar, p)
    apply_burn_in_shift(canvas, ctx)


class TimeProgressApp(AppPlugin[TimeProgressConfig]):
    manifest = AppManifest(
        id="time_progress",
        name="Time progress",
        description="See how much of the day, week, month and year has elapsed.",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.UTILITIES,
        icon_art=(".......", "#####.#", ".......", "###...#", ".......", "##....#", "......."),
        min_width=64,
        min_height=32,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        refresh_interval=60.0,
        frame_interval=60.0,
    )
    Config = TimeProgressConfig

    def __init__(self, config: TimeProgressConfig) -> None:
        super().__init__(config)
        self._zone = ZoneInfo(config.timezone) if config.timezone else None
        self._state: dict[str, Any] = {}
        # Share the immutable reading across renders without retaining other
        # screens' configuration. A UTC key keeps both autumn folds distinct.
        self._reading = lru_cache(maxsize=1)(_periods)

    async def update(self, ctx: UpdateContext) -> None:
        zone = self._zone or ctx.preferences.timezone
        local = ctx.now.astimezone(zone)
        minute = ctx.now.astimezone(UTC).replace(second=0, microsecond=0)
        periods = self._reading(minute, zone, self.config.week_start)
        self._state = {
            "timezone": str(zone or local.tzname() or "--"),
            "week_start": self.config.week_start,
            "iso": local.isoformat(timespec="minutes"),
            **{p.name.lower(): p.state() for p in periods},
        }

    def state(self) -> dict[str, Any]:
        return dict(self._state)

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        zone = self._zone or ctx.preferences.timezone
        local = ctx.now.astimezone(zone)
        minute = ctx.now.astimezone(UTC).replace(second=0, microsecond=0)
        periods = self._reading(minute, zone, self.config.week_start)
        if ctx.profile is RenderProfile.MATRIX:
            _matrix(canvas, ctx, local, periods)
        else:
            ctx = replace(ctx, preferences=replace(ctx.preferences, timezone=zone))
            _page(canvas, ctx, local, periods)

    def next_change(self, ctx: RenderContext) -> datetime:
        return next_minute(ctx.now.astimezone(UTC))
