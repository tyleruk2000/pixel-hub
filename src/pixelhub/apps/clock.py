"""A retro LED clock: large HH:MM, optional seconds, date line and seconds ticker."""

from __future__ import annotations

import zoneinfo
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.apps.clock_hires import ClockFace, draw_colour, draw_eink
from pixelhub.render.color import AMBER, scale
from pixelhub.sdk import (
    RGB,
    AppCategory,
    AppManifest,
    AppPlugin,
    BitmapFont,
    Canvas,
    ColorValue,
    Preferences,
    RenderContext,
    RenderProfile,
    TimeZoneName,
    UpdateContext,
    load_font,
)

DATE_DIM = 0.5
TICKER_DOTS = 60
TICK_ELAPSED_DIM = 0.4
TICK_TRACK_DIM = 0.12


class ClockConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timezone: TimeZoneName | None = Field(
        default=None,
        description="IANA time zone, e.g. 'Europe/London'. Empty follows the system setting.",
    )
    hour_format: Literal[12, 24] | None = Field(
        default=None, description="12 or 24. Empty follows the system setting."
    )
    show_seconds: bool = Field(default=False, description="Small seconds digits after HH:MM")
    seconds_ticker: bool = Field(default=True, description="A row of 60 dots filling each minute")
    show_date: bool = True
    date_format: str = Field(default="%a %d %b", min_length=1, description="strftime format")
    uppercase_date: bool = True
    blink_colon: bool = False
    color: ColorValue = AMBER
    date_color: ColorValue | None = Field(
        default=None, description="Defaults to a dimmed version of 'color'"
    )

    @field_validator("timezone", mode="before")
    @classmethod
    def _empty_zone_follows_system(cls, value: object) -> object:
        return None if value == "" else value


@dataclass(frozen=True, slots=True)
class _Style:
    """One candidate size; the clock uses the largest that fits the canvas."""

    digits: BitmapFont
    digit_scale: int
    seconds: BitmapFont
    meridiem: BitmapFont
    date: BitmapFont
    gap: int
    """Vertical pixels between the time, date and ticker rows."""


def _styles() -> tuple[_Style, ...]:
    big, small, tiny = load_font("10x20"), load_font("6x10"), load_font("tom-thumb")
    return (
        _Style(big, 2, load_font("7x13B"), small, small, gap=7),
        _Style(big, 1, load_font("4x6"), tiny, small, gap=4),
        _Style(load_font("7x13B"), 1, tiny, tiny, tiny, gap=3),
        _Style(load_font("5x8"), 1, tiny, tiny, tiny, gap=2),
    )


class ClockApp(AppPlugin[ClockConfig]):
    manifest = AppManifest(
        category=AppCategory.UTILITIES,
        id="clock",
        name="Clock",
        description="Large retro LED clock with date and seconds ticker.",
        icon="clock",
        version="1.0.0",
        author="PixelHub",
        min_width=32,
        min_height=16,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        refresh_interval=1.0,
        frame_interval=1.0,
    )
    Config = ClockConfig

    def __init__(self, config: ClockConfig) -> None:
        super().__init__(config)
        self._zone = zoneinfo.ZoneInfo(config.timezone) if config.timezone else None
        self._state: dict[str, Any] = {}

    def _local(self, now: datetime, preferences: Preferences) -> datetime:
        return now.astimezone(self._zone) if self._zone else preferences.localize(now)

    def _hour_format(self, preferences: Preferences) -> int:
        return self.config.hour_format or preferences.hour_format

    async def update(self, ctx: UpdateContext) -> None:
        local = self._local(ctx.now, ctx.preferences)
        hours, minutes, seconds, meridiem = self._parts(local, self._hour_format(ctx.preferences))
        self._state = {
            "iso": local.isoformat(timespec="seconds"),
            "time": f"{hours}:{minutes}",
            "seconds": seconds,
            "meridiem": meridiem,
            "date": self._date_text(local),
            "timezone": self.config.timezone or str(local.tzname()),
        }

    def state(self) -> dict[str, Any]:
        return dict(self._state)

    @staticmethod
    def _parts(local: datetime, hour_format: int) -> tuple[str, str, str, str | None]:
        if hour_format == 24:  # noqa: PLR2004
            return f"{local.hour:02d}", f"{local.minute:02d}", f"{local.second:02d}", None
        hour = local.hour % 12 or 12
        meridiem = "AM" if local.hour < 12 else "PM"  # noqa: PLR2004
        return str(hour), f"{local.minute:02d}", f"{local.second:02d}", meridiem

    def _date_text(self, local: datetime) -> str:
        text = local.strftime(self.config.date_format)
        return text.upper() if self.config.uppercase_date else text

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        local = self._local(ctx.now, ctx.preferences)
        hours, minutes, seconds, meridiem = self._parts(local, self._hour_format(ctx.preferences))
        suffix = seconds if self.config.show_seconds else meridiem
        date = self._date_text(local) if self.config.show_date else None
        if ctx.profile is RenderProfile.EINK:
            # No seconds and no blinking: e-paper redraws at most once a minute.
            draw_eink(canvas, ClockFace(hours, minutes, meridiem, date, local.second))
            return
        if ctx.profile is RenderProfile.COLOUR:
            colon = not self.config.blink_colon or local.second % 2 == 0
            face = ClockFace(hours, minutes, suffix, date, local.second, colon)
            draw_colour(
                canvas,
                face,
                self.config.color,
                self.config.date_color,
                ticker=self.config.seconds_ticker,
            )
            return
        layout = _fit(canvas, f"{hours}:{minutes}", suffix, date, self.config)
        layout.draw(canvas, self.config, local.second)

    def next_change(self, ctx: RenderContext) -> datetime | None:
        """The next second, or the next minute where nothing shows seconds (e-paper)."""
        seconds_shown = self.config.show_seconds or self.config.seconds_ticker
        seconds_shown = seconds_shown or self.config.blink_colon
        step = 1 if seconds_shown and ctx.profile is not RenderProfile.EINK else 60
        now = ctx.now.replace(microsecond=0)
        return now + timedelta(seconds=step - now.second % step)


def _fit(
    canvas: Canvas, time: str, suffix: str | None, date: str | None, config: ClockConfig
) -> _Layout:
    """The largest style that fits, dropping the ticker and then the date if necessary."""
    styles = _styles()
    options = [(date, config.seconds_ticker), (date, False), (None, False)]
    for option_date, ticker in options:
        for style in styles:
            layout = _Layout(style, time, suffix, option_date, config=config, ticker=ticker)
            if layout.width <= canvas.width and layout.height <= canvas.height:
                return layout
    return _Layout(styles[-1], time, None, None, config=config, ticker=False)


@dataclass(frozen=True, slots=True)
class _TimeRun:
    """Pen positions for HH:MM: monospaced digits (so the clock never jitters) and a tight colon."""

    text: str
    pens: tuple[int, ...]
    lead: int
    """Left bearing of a digit cell; the run's ink starts this far right of its origin."""
    width: int
    top: int
    """Top of the digit ink below the line-box top."""
    height: int

    @classmethod
    def build(cls, style: _Style, text: str) -> _TimeRun:
        font, sc = style.digits, style.digit_scale
        digit, colon = font.glyph("0"), font.glyph(":")
        digits_box = font.ink_box("0123456789", sc)
        if digits_box is None:
            raise ValueError(f"font {font.name} has no digit glyphs")
        colon_cell = (colon.width + 4) * sc
        pens: list[int] = []
        pen = 0
        for ch in text:
            if ch == ":":
                pens.append(pen + (colon_cell - colon.width * sc) // 2 - colon.x_offset * sc)
                pen += colon_cell
            else:
                pens.append(pen)
                pen += digit.advance * sc
        lead = digit.x_offset * sc
        trail = (digit.advance - digit.x_offset - digit.width) * sc
        return cls(text, tuple(pens), lead, pen - lead - trail, digits_box.top, digits_box.height)


class _Layout:
    def __init__(
        self,
        style: _Style,
        time: str,
        suffix: str | None,
        date: str | None,
        *,
        config: ClockConfig,
        ticker: bool,
    ) -> None:
        self.style = style
        self.run = _TimeRun.build(style, time)
        self.suffix = suffix
        # Seconds sit on the digits' baseline; AM/PM hangs from their top.
        self.suffix_font = style.meridiem if not config.show_seconds else style.seconds
        self.suffix_on_top = not config.show_seconds
        self.suffix_gap = 2 * style.digit_scale
        self.suffix_box = self.suffix_font.ink_box(suffix) if suffix else None
        self.date = date
        self.date_box = style.date.ink_box(date) if date else None
        self.ticker = ticker

        self.time_width = self.run.width
        if self.suffix_box is not None:
            self.time_width += self.suffix_gap + self.suffix_box.width
        self.width = self.time_width
        self.height = self.run.height
        if self.date_box is not None:
            self.width = max(self.width, self.date_box.width)
            self.height += style.gap + self.date_box.height
        if ticker:
            self.width = max(self.width, TICKER_DOTS)
            self.height += style.gap + 1

    def draw(self, canvas: Canvas, config: ClockConfig, second: int) -> None:
        top = (canvas.height - self.height) // 2
        self._draw_time(canvas, config, second, top)
        y = top + self.run.height
        if self.date is not None and self.date_box is not None:
            y += self.style.gap
            color = config.date_color or scale(config.color, DATE_DIM)
            x = (canvas.width - self.date_box.width) // 2 - self.date_box.left
            canvas.text(x, y - self.date_box.top, self.date, self.style.date, color)
            y += self.date_box.height
        if self.ticker:
            _draw_ticker(canvas, y + self.style.gap, second, config.color)

    def _draw_time(self, canvas: Canvas, config: ClockConfig, second: int, top: int) -> None:
        run, font, sc = self.run, self.style.digits, self.style.digit_scale
        left = (canvas.width - self.time_width) // 2
        origin_x, origin_y = left - run.lead, top - run.top
        colon_on = not config.blink_colon or second % 2 == 0
        for ch, pen in zip(run.text, run.pens, strict=True):
            if ch != ":" or colon_on:
                canvas.text(origin_x + pen, origin_y, ch, font, config.color, scale=sc)
        if self.suffix is not None and self.suffix_box is not None:
            box = self.suffix_box
            x = left + run.width + self.suffix_gap - box.left
            y = top - box.top if self.suffix_on_top else top + run.height - box.bottom
            canvas.text(x, y, self.suffix, self.suffix_font, config.color)


def _draw_ticker(canvas: Canvas, y: int, second: int, color: RGB) -> None:
    """60 dots: elapsed seconds lit softly, the current second at full brightness."""
    pitch = 2 if canvas.width >= TICKER_DOTS * 2 + 4 else 1
    left = (canvas.width - (TICKER_DOTS - 1) * pitch - 1) // 2
    elapsed, track = scale(color, TICK_ELAPSED_DIM), scale(color, TICK_TRACK_DIM)
    for i in range(TICKER_DOTS):
        dot = elapsed if i < second else color if i == second else track
        canvas.pixel(left + i * pitch, y, dot)
