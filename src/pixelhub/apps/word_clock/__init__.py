"""Exact, minute-by-minute English time on a typographic clock face."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.render import RGB, Align, Canvas, load_font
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
from pixelhub.sdk.hires import Metrics, Style, cap, draw_text, fit_size, style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page, next_minute
from pixelhub.sdk.screen import LABEL, TEXT, Rect
from pixelhub.sdk.vector import Pen

_NUMBERS = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
    "twenty",
]
_QUARTER = 15
_HALF = 30
_NOON = 12


class WordClockConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timezone: TimeZoneName | None = Field(
        default=None, description="IANA time zone. Leave empty to follow the system setting."
    )

    @field_validator("timezone", mode="before")
    @classmethod
    def _empty_zone_follows_system(cls, value: object) -> object:
        return None if value == "" else value


def _phrase(local: datetime) -> tuple[str, ...]:
    """Break at natural pauses. The longest line is 12 characters on a 64px matrix."""
    past = local.minute <= _HALF
    hour = (local.hour + int(not past)) % 24
    target = {0: "midnight", _NOON: "noon"}.get(hour, _NUMBERS[hour % 12])
    if not local.minute:
        return (target,) if hour % 12 == 0 else (target, "o'clock")
    minutes = local.minute if past else 60 - local.minute
    direction = "past" if past else "to"
    if minutes == _QUARTER:
        return "quarter", direction, target
    if minutes == _HALF:
        return "half", direction, target
    number = _NUMBERS[minutes] if minutes < len(_NUMBERS) else "twenty-" + _NUMBERS[minutes % 10]
    unit = "minute" if minutes == 1 else "minutes"
    return number, f"{unit} {direction}", target


def _tones(count: int, text: RGB, muted: RGB, accent: RGB) -> tuple[RGB, ...]:
    """Always highlight the hour, including 'noon' and 'eleven o'clock'."""
    return {1: (accent,), 2: (accent, muted), 3: (text, muted, accent)}[count]


def _matrix(canvas: Canvas, lines: tuple[str, ...]) -> None:
    rows = Rect(0, 0, canvas.width, canvas.height).rows(len(lines))
    colors = _tones(len(lines), TEXT, LABEL, AMBER)
    for index, (line, row, color) in enumerate(zip(lines, rows, colors, strict=True)):
        text = line.upper()
        connector = index == 1
        for family in ("10x20", "7x13B", "6x10", "5x8"):
            font = load_font(family)
            if font.line_height > row.height or font.text_width(text) > row.width - 2:
                continue
            if connector and font.line_height > row.height * 0.8:
                continue
            break
        ink = font.ink_box(text)
        if ink:
            y = row.y + (row.height - ink.height) // 2 - ink.top
            canvas.text(row.width // 2, y, text, font, color, align=Align.CENTER)


def _dial(canvas: Canvas, style: Style, rect: Rect, local: datetime) -> None:
    radius = min(rect.width, rect.height) * 0.46
    cx, cy = rect.x + rect.width / 2, rect.y + rect.height / 2

    def point(tick: float, reach: float) -> tuple[float, float]:
        angle = math.tau * tick / 60
        return cx + math.sin(angle) * radius * reach, cy - math.cos(angle) * radius * reach

    with Pen(canvas, style, rect) as pen:
        pen.circle(cx, cy, radius, fill=style.panel)
        for tick in range(60):
            if tick % 5:
                pen.line([point(tick, 0.95), point(tick, 1)], style.muted, max(1.5, radius * 0.012))
            else:
                pen.line([point(tick, 0.84), point(tick, 1)], style.text, max(2, radius * 0.034))
        hour = local.hour * 5 + local.minute / 12
        pen.line([point(hour, -0.1), point(hour, 0.49)], style.text, radius * 0.085)
        pen.line(
            [point(local.minute, -0.15), point(local.minute, 0.75)], style.accent, radius * 0.045
        )
        pen.circle(cx, cy, radius * 0.075, fill=style.text)
        pen.circle(cx, cy, radius * 0.035, fill=style.background)


def _page(canvas: Canvas, ctx: RenderContext, local: datetime, lines: tuple[str, ...]) -> None:
    style = style_for(ctx)
    body = draw_page(
        canvas,
        ctx,
        style,
        title="Word clock",
        context=local.date().isoformat(),
        footer=local.tzname() or "--",
    )
    if body.height > body.width:
        height = min(body.width, body.height // 2)
        dial = Rect(body.x, body.y, body.width, height)
        phrase = Rect(body.x, dial.bottom, body.width, body.height - height)
    else:
        dial, phrase = body.columns([min(body.height, body.width * 2 // 5), 0])
    _dial(canvas, style, dial, local)
    # Keep the connecting words subordinate even on narrow, very tall panels.
    minimum = Metrics.of(canvas.width, canvas.height).label_for(style)
    block = min(phrase.height, round(phrase.width * 1.25))
    rows = phrase.inset(4, (phrase.height - block) // 2 + block // 12).rows(len(lines))
    first_size = fit_size(
        lines[0].upper(), rows[0].width, max_size=round(rows[0].height * 0.85), weight="semibold"
    )
    colors = _tones(len(lines), style.text, style.muted, style.accent)
    for index, (line, row, color) in enumerate(zip(lines, rows, colors, strict=True)):
        text = line.upper()
        connector = index == 1
        size = fit_size(
            text,
            row.width,
            max_size=max(minimum, round(first_size * 0.72 if connector else row.height * 0.85)),
            weight="semibold",
        )
        draw_text(
            canvas,
            style,
            row.x + row.width // 2,
            row.y + (row.height + cap(size)) // 2,
            text,
            size=size,
            color=color,
            align=Align.CENTER,
            weight="semibold",
        )
    apply_burn_in_shift(canvas, ctx)


class WordClockApp(AppPlugin[WordClockConfig]):
    manifest = AppManifest(
        id="word_clock",
        name="Word clock",
        description="Read the local time in English, down to the minute.",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.UTILITIES,
        icon_art=("#######", "#.....#", "#.###.#", "#.....#", "#.##..#", "##.####", ".#....."),
        min_width=64,
        min_height=32,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        refresh_interval=60.0,
        frame_interval=60.0,
    )
    Config = WordClockConfig

    def __init__(self, config: WordClockConfig) -> None:
        super().__init__(config)
        self._zone = ZoneInfo(config.timezone) if config.timezone else None
        self._state: dict[str, Any] = {}

    async def update(self, ctx: UpdateContext) -> None:
        zone = self._zone or ctx.preferences.timezone
        local = ctx.now.astimezone(zone)
        self._state = {
            "phrase": " ".join(_phrase(local)),
            "time": local.strftime("%H:%M"),
            "iso": local.isoformat(timespec="minutes"),
            "timezone": str(zone or local.tzname() or "--"),
        }

    def state(self) -> dict[str, Any]:
        return dict(self._state)

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        zone = self._zone or ctx.preferences.timezone
        local = ctx.now.astimezone(zone)
        lines = _phrase(local)
        if ctx.profile is RenderProfile.MATRIX:
            _matrix(canvas, lines)
        else:
            ctx = replace(ctx, preferences=replace(ctx.preferences, timezone=zone))
            _page(canvas, ctx, local, lines)

    def next_change(self, ctx: RenderContext) -> datetime:
        return next_minute(ctx.now.astimezone(UTC))
