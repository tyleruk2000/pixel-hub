"""Weather from Open-Meteo: now, details, the next hours and the next days.

Location and units follow Settings unless this app's config overrides them (for
a second city, add the coordinates here). Without any location the app says so
instead of guessing. Pages rotate every ``page_seconds``.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pixelhub.apps import weather_hires as hires
from pixelhub.apps.weather_icons import LARGE, SMALL, Icon, condition_text, icon_for
from pixelhub.providers.openmeteo import (
    ATTRIBUTION,
    ATTRIBUTION_URL,
    DailyPoint,
    Forecast,
    HourlyPoint,
    OpenMeteoForecast,
    upcoming,
)
from pixelhub.sdk import (
    RGB,
    Align,
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    DataSubscription,
    Freshness,
    Location,
    Preferences,
    Rect,
    RenderContext,
    RenderProfile,
    Row,
    UpdateContext,
    draw_data_notice,
    draw_frame,
    draw_notice,
    frame_layout,
    load_font,
)
from pixelhub.sdk.hires import style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
)
from pixelhub.sdk.screen import ACCENT, CAUTION, FAINT, LABEL, TEXT, fit_text
from pixelhub.sdk.widgets import MISSING, draw_rows, draw_sparkline, page_index

Units = Literal["metric", "imperial"]
Page = Literal["now", "details", "hourly", "daily"]

HOT: RGB = (255, 150, 60)
COLD: RGB = (110, 180, 255)
RAIN: RGB = (80, 150, 255)
COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
HOURLY_STEP = 3
"""Hours between columns on the hourly page."""


class WeatherConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location_name: str | None = Field(
        default=None,
        max_length=20,
        description="Name shown in the header. Empty uses the name from Settings.",
    )
    latitude: float | None = Field(
        default=None,
        ge=-90,
        le=90,
        description="Show another place: latitude and longitude. Empty uses Settings.",
    )
    longitude: float | None = Field(default=None, ge=-180, le=180)
    units: Units | None = Field(default=None, description="Empty follows Settings.")
    page_seconds: int = Field(default=8, ge=3, le=300, description="Seconds per page.")
    notify_rain: bool = Field(
        default=False,
        description="Send weather.rain and weather.dry when live conditions change. "
        "Add a rain trigger in Automation to show it.",
    )
    show_details: bool = Field(default=True, description="Humidity, pressure, wind and sun.")
    show_hourly: bool = Field(default=True, description="The next 18 hours.")
    show_daily: bool = Field(default=True, description="The next five days.")

    @model_validator(mode="after")
    def _both_or_neither(self) -> Self:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("give both latitude and longitude, or neither")
        return self


# -- formatting ----------------------------------------------------------------------------


def to_units(celsius: float | None, units: Units) -> int | None:
    if celsius is None:
        return None
    return round(celsius * 9 / 5 + 32) if units == "imperial" else round(celsius)


def temp_text(celsius: float | None, units: Units) -> str:
    value = to_units(celsius, units)
    return MISSING if value is None else f"{value}°"


def wind_text(kmh: float | None, units: Units) -> str:
    if kmh is None:
        return MISSING
    return f"{round(kmh / 1.609344)} MPH" if units == "imperial" else f"{round(kmh)} KMH"


def pressure_text(hpa: float | None, units: Units) -> str:
    if hpa is None:
        return MISSING
    return f"{hpa / 33.8638866667:.2f} INHG" if units == "imperial" else f"{round(hpa)} HPA"


def compass(degrees: float | None) -> str | None:
    if degrees is None:
        return None
    return COMPASS[round(degrees / 45) % 8]


def percent(value: float | None) -> str:
    return MISSING if value is None else f"{round(value)}%"


def temp_color(celsius: float | None) -> RGB:
    if celsius is None:
        return FAINT
    if celsius >= 25:  # noqa: PLR2004
        return HOT
    if celsius <= 0:
        return COLD
    return TEXT


@dataclass(frozen=True, slots=True)
class _Place:
    name: str
    location: Location


def _place(config: WeatherConfig, preferences: Preferences) -> _Place | None:
    if config.latitude is not None and config.longitude is not None:
        location = Location(config.location_name or "", config.latitude, config.longitude)
    elif preferences.location is not None:
        location = preferences.location
    else:
        return None
    name = config.location_name or location.name
    if not name:
        ns = "N" if location.latitude >= 0 else "S"
        ew = "E" if location.longitude >= 0 else "W"
        name = f"{abs(location.latitude):.1f}{ns} {abs(location.longitude):.1f}{ew}"
    return _Place(name.upper(), location)


class WeatherApp(AppPlugin[WeatherConfig]):
    manifest = AppManifest(
        id="weather",
        name="Weather",
        description="Current conditions and forecast for your location, from Open-Meteo.",
        icon="weather",
        icon_art=(
            "..#....",
            "#.#.#..",
            ".###...",
            "##.###.",
            ".#####.",
            "#######",
            ".......",
        ),
        category=AppCategory.WEATHER,
        version="1.0.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        frame_interval=1.0,
        refresh_interval=60.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        required_providers=(OpenMeteoForecast.id,),
        attribution=ATTRIBUTION,
        attribution_url=ATTRIBUTION_URL,
    )
    Config = WeatherConfig

    def __init__(self, config: WeatherConfig) -> None:
        super().__init__(config)
        self._place: _Place | None = None
        self._forecast: DataSubscription[Forecast] | None = None
        self._units: Units = config.units or "metric"
        self._timezone: tzinfo | None = None
        self._events: AppContext | None = None
        self._raining: bool | None = None

    async def start(self, ctx: AppContext) -> None:
        self._place = _place(self.config, ctx.preferences)
        self._events = ctx if self.config.notify_rain else None
        self._units = self.config.units or ctx.preferences.units
        self._timezone = ctx.preferences.timezone
        if self._place is not None:
            loc = self._place.location
            self._forecast = ctx.subscribe(OpenMeteoForecast(loc.latitude, loc.longitude))

    async def update(self, ctx: UpdateContext) -> None:
        """Only live transitions matter, including when a trigger keeps us off screen."""
        if self._events is None or self._forecast is None:
            return
        snap = self._forecast.snapshot
        if (
            not snap
            or snap.simulated
            or snap.is_stale(ctx.now)
            or self._forecast.status().last_error
        ):
            return
        icon = icon_for(snap.value.current.code)
        if icon is None:
            return
        raining = icon in (Icon.RAIN, Icon.DRIZZLE, Icon.THUNDER)
        previous, self._raining = self._raining, raining
        if previous is None or previous == raining:
            return
        # Keep alternate locations independent without exposing coordinates in an alert.
        key = hashlib.sha256(str(self._forecast.key).encode()).hexdigest()[:20]
        self._events.emit_event(
            "weather.rain" if raining else "weather.dry",
            "Rain or storms reported" if raining else "Rain or storms ended",
            detail=condition_text(snap.value.current.code),
            dedupe_key=f"weather:{key}",
        )

    async def stop(self) -> None:
        self._events = None
        self._raining = None
        if self._forecast is not None:
            self._forecast.close()
            self._forecast = None

    def _pages(self) -> list[Page]:
        pages: list[Page] = ["now"]
        if self.config.show_details:
            pages.append("details")
        if self.config.show_hourly:
            pages.append("hourly")
        if self.config.show_daily:
            pages.append("daily")
        return pages

    # -- view model --------------------------------------------------------------------

    def state(self) -> dict[str, Any]:
        units = self._units
        snapshot = self._forecast.snapshot if self._forecast is not None else None
        base: dict[str, Any] = {
            "location": self._place.name if self._place else None,
            "units": units,
            "attribution": ATTRIBUTION,
            "simulated": snapshot.simulated if snapshot else False,
            "fetched_at": snapshot.fetched_at.isoformat() if snapshot else None,
        }
        if snapshot is None:
            return {**base, "current": None, "hourly": [], "daily": []}
        f = snapshot.value
        c = f.current
        return {
            **base,
            "current": {
                "time": c.time.isoformat(),
                "temperature": to_units(c.temperature_c, units),
                "feels_like": to_units(c.apparent_c, units),
                "condition": condition_text(c.code),
                "weather_code": c.code,
                "is_day": c.is_day,
                "humidity_pct": c.humidity_pct,
                "pressure": pressure_text(c.pressure_hpa, units),
                "wind": wind_text(c.wind_kmh, units),
                "wind_from": compass(c.wind_direction),
                "gust": wind_text(c.gust_kmh, units),
            },
            "hourly": [
                {
                    "time": h.time.isoformat(),
                    "temperature": to_units(h.temperature_c, units),
                    "weather_code": h.code,
                    "precipitation_pct": h.precipitation_pct,
                }
                for h in f.hourly
            ],
            "daily": [
                {
                    "date": d.day.isoformat(),
                    "high": to_units(d.max_c, units),
                    "low": to_units(d.min_c, units),
                    "weather_code": d.code,
                    "precipitation_pct": d.precipitation_pct,
                    "sunrise": d.sunrise.isoformat() if d.sunrise else None,
                    "sunset": d.sunset.isoformat() if d.sunset else None,
                }
                for d in f.daily
            ],
        }

    # -- pixels ------------------------------------------------------------------------

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        self._units = self.config.units or ctx.preferences.units
        self._timezone = ctx.preferences.timezone
        if ctx.profile is not RenderProfile.MATRIX:
            self._render_hires(canvas, ctx)
            return
        if self._place is None:
            body = draw_frame(canvas, ctx, title="WEATHER", rule=CAUTION)
            draw_notice(canvas, body, "SET LOCATION", ["IN THE WEB UI", "UNDER SETTINGS"])
            return
        data = Freshness.of(self._forecast, ctx.now)
        snapshot = self._forecast.snapshot if self._forecast is not None else None
        pages = self._pages()
        page = pages[page_index(ctx.now, self.config.page_seconds, len(pages))]
        title = {"now": "WEATHER", "details": "DETAILS", "hourly": "HOURLY", "daily": "FORECAST"}
        footer = ""
        if snapshot is not None:
            footer = self._footer(snapshot.value, page)
        body = draw_frame(
            canvas,
            ctx,
            title=title[page] if snapshot is not None else "WEATHER",
            context=self._place.name,
            footer=footer,
            data=data,
        )
        if snapshot is None:
            draw_data_notice(canvas, body, data)
            return
        forecast = snapshot.value
        compact = frame_layout(canvas.width, canvas.height).compact
        if page == "now":
            self._draw_now(canvas, body, forecast, compact=compact)
        elif page == "details":
            self._draw_details(canvas, body, forecast, compact=compact)
        elif page == "hourly":
            self._draw_hourly(canvas, body, forecast, ctx.now, compact=compact)
        else:
            self._draw_daily(canvas, body, forecast, ctx.now, compact=compact)

    def _render_hires(self, canvas: Canvas, ctx: RenderContext) -> None:
        """One rich page on colour screens, a calm one on paper (``weather_hires``)."""
        style = style_for(ctx)
        place = self._place.name.title() if self._place else ""
        snapshot = self._forecast.snapshot if self._forecast is not None else None
        data = Freshness.of(self._forecast, ctx.now)
        body = draw_page(
            canvas,
            ctx,
            style,
            title="Weather",
            context=place,
            footer="Open-Meteo.com",
            data=data if self._place is not None else None,
            updated=snapshot.fetched_at if snapshot else None,
        )
        if self._place is None:
            draw_page_notice(canvas, style, body, "Set your location", ["Settings, in the web UI"])
        elif snapshot is None:
            draw_page_data_notice(canvas, style, body, data)
        else:
            wx = hires.Wx(snapshot.value, self._units == "imperial", ctx)
            (hires.draw_paper if style.eink else hires.draw_colour)(canvas, style, body, wx)
        apply_burn_in_shift(canvas, ctx)

    def next_change(self, ctx: RenderContext) -> datetime | None:
        """Paper: when new data is due or the hour turns; other displays tick normally."""
        if ctx.profile is not RenderProfile.EINK:
            return None
        snapshot = self._forecast.snapshot if self._forecast is not None else None
        fetched = snapshot.fetched_at if snapshot else None
        return hires.paper_next_change(fetched, ctx.now, OpenMeteoForecast.refresh_interval)

    def _local(self, at: datetime) -> datetime:
        return at.astimezone(self._timezone) if self._timezone else at.astimezone()

    def _footer(self, forecast: Forecast, page: Page) -> str:
        c = forecast.current
        units = self._units
        if page == "now":
            wind = wind_text(c.wind_kmh, units)
            direction = compass(c.wind_direction)
            if direction and c.wind_kmh is not None:
                wind = f"{wind} {direction}"
            rain = forecast.daily[0].precipitation_pct if forecast.daily else None
            return f"WIND {wind}  RAIN {percent(rain)}"
        if page == "details":
            return condition_text(c.code) or ""
        return "OPEN-METEO.COM"

    def _draw_now(self, canvas: Canvas, body: Rect, forecast: Forecast, *, compact: bool) -> None:
        c = forecast.current
        units = self._units
        today = forecast.daily[0] if forecast.daily else None
        icon = icon_for(c.code, is_day=c.is_day)
        big = load_font("9x18B" if not compact else "7x13B")
        small = load_font("5x8")
        tiny = load_font("4x6")
        temp = temp_text(c.temperature_c, units)
        icon_x, icon_y = body.x + 1, body.y + (2 if not compact else 1)
        if icon is not None:
            LARGE[icon].draw(canvas, icon_x, icon_y)
        box = big.ink_box("0123456789")
        top = box.top if box else 0
        temp_x = icon_x + 20
        temp_y = icon_y + (16 - (box.height if box else 0)) // 2 - top
        canvas.text(temp_x, temp_y, temp, big, temp_color(c.temperature_c))

        hi = temp_text(today.max_c if today else None, units)
        lo = temp_text(today.min_c if today else None, units)
        condition = condition_text(c.code, short=compact) or MISSING
        if compact:
            hl = f"{hi}/{lo}"
            hl_width = tiny.text_width(hl)
            y = body.bottom - tiny.line_height
            canvas.text(body.right, y, hl, tiny, LABEL, align=Align.RIGHT)
            room = body.width - hl_width - 4
            canvas.text(body.x + 1, y, fit_text(condition, tiny, room), tiny, TEXT)
            return
        # Right column: today's high and low, labels dim, values right-aligned.
        for i, (label, value, color) in enumerate(
            (("H", hi, HOT if today and (today.max_c or 0) >= 25 else TEXT), ("L", lo, COLD))  # noqa: PLR2004
        ):
            y = icon_y + 1 + i * 9
            canvas.text(body.right, y, value, small, color, align=Align.RIGHT)
            canvas.text(body.right - 22, y + 1, label, tiny, LABEL)
        y = icon_y + 21
        canvas.text(body.x + 1, y, fit_text(condition, small, body.width - 2), small, TEXT)
        feels = temp_text(c.apparent_c, units)
        humidity = percent(c.humidity_pct)
        x = body.x + 1
        y += 12
        for label, value in (("FEELS", feels), ("HUM", humidity)):
            x += canvas.text(x, y, label, tiny, LABEL) + 3
            x += canvas.text(x, y, value, tiny, TEXT) + 8

    def _draw_details(
        self, canvas: Canvas, body: Rect, forecast: Forecast, *, compact: bool
    ) -> None:
        c = forecast.current
        units = self._units
        today = forecast.daily[0] if forecast.daily else None
        wind = wind_text(c.wind_kmh, units)
        if c.wind_kmh is not None and (direction := compass(c.wind_direction)):
            wind = f"{wind} {direction}"
        gust = None if c.gust_kmh is None else wind_text(c.gust_kmh, units)
        sun = None
        if today and today.sunrise and today.sunset:
            sun = f"{self._local(today.sunrise):%H:%M} {self._local(today.sunset):%H:%M}"
        rows = [
            Row("HUMIDITY", percent(c.humidity_pct) if c.humidity_pct is not None else None),
            Row("WIND", wind if c.wind_kmh is not None else None),
            Row("GUSTS", gust),
            Row("PRESSURE", pressure_text(c.pressure_hpa, units) if c.pressure_hpa else None),
            Row("SUN", sun, CAUTION),
        ]
        tiny = load_font("4x6")
        if compact:
            rows = [
                Row("HUM", rows[0].value),
                Row("WIND", rows[1].value),
                Row("PRES", rows[3].value),
            ]
            draw_rows(
                canvas,
                body.inset(1, 0),
                rows,
                label_font=tiny,
                value_font=tiny,
                row_height=8,
            )
            return
        draw_rows(
            canvas,
            Rect(body.x + 1, body.y + 1, body.width - 1, body.height - 1),
            rows,
            label_font=tiny,
            value_font=load_font("5x8"),
            row_height=9,
            gap=6,
        )

    def _draw_hourly(
        self, canvas: Canvas, body: Rect, forecast: Forecast, now: datetime, *, compact: bool
    ) -> None:
        points = upcoming(forecast.hourly, now)
        columns = 3 if compact else 6
        picks: list[HourlyPoint] = points[::HOURLY_STEP][:columns]
        tiny = load_font("4x6")
        small = load_font("5x8")
        width = body.width // columns
        for i, point in enumerate(picks):
            cx = body.x + i * width + width // 2
            y = body.y + (1 if not compact else 0)
            label = "NOW" if i == 0 else f"{self._local(point.time):%H}"
            canvas.text(cx, y, label, tiny, TEXT if i == 0 else LABEL, align=Align.CENTER)
            icon = icon_for(point.code, is_day=point.is_day)
            if icon is not None:
                SMALL[icon].draw(canvas, cx - 4, y + 7)
            temp = temp_text(point.temperature_c, self._units)
            font = tiny if compact else small
            canvas.text(cx, y + 16, temp, font, temp_color(point.temperature_c), align=Align.CENTER)
            if not compact:
                canvas.text(
                    cx, y + 26, percent(point.precipitation_pct), tiny, RAIN, align=Align.CENTER
                )
        if not compact:
            temps: list[float | None] = [p.temperature_c for p in points[: columns * HOURLY_STEP]]
            plot = Rect(body.x + 1, body.bottom - 9, body.width - 2, 8)
            canvas.hline(plot.x, plot.bottom, plot.width, FAINT)
            draw_sparkline(canvas, plot, temps, ACCENT)

    def _draw_daily(
        self, canvas: Canvas, body: Rect, forecast: Forecast, now: datetime, *, compact: bool
    ) -> None:
        today = self._local(now).date()
        days = [d for d in forecast.daily if d.day >= today]
        tiny = load_font("4x6")
        small = load_font("5x8")
        if compact:
            for i, day in enumerate(days[:3]):
                y = body.y + i * 8
                self._daily_row(canvas, body, y, day, today=today)
            return
        columns = 5
        width = body.width // columns
        for i, day in enumerate(days[:columns]):
            cx = body.x + i * width + width // 2
            y = body.y + 1
            name = "TODAY" if day.day == today else day.day.strftime("%a").upper()
            canvas.text(cx, y, name, tiny, TEXT if day.day == today else LABEL, align=Align.CENTER)
            icon = icon_for(day.code)
            if icon is not None:
                LARGE[icon].draw(canvas, cx - 8, y + 8)
            canvas.text(
                cx, y + 26, temp_text(day.max_c, self._units), small, TEXT, align=Align.CENTER
            )
            canvas.text(
                cx, y + 36, temp_text(day.min_c, self._units), tiny, COLD, align=Align.CENTER
            )

    def _daily_row(
        self, canvas: Canvas, body: Rect, y: int, day: DailyPoint, *, today: date
    ) -> None:
        font = load_font("4x6")
        name = "TDY" if day.day == today else day.day.strftime("%a").upper()
        canvas.text(body.x + 1, y + 1, name, font, TEXT if day.day == today else LABEL)
        icon = icon_for(day.code)
        if icon is not None:
            SMALL[icon].draw(canvas, body.x + 16, y)
        hi = temp_text(day.max_c, self._units)
        lo = temp_text(day.min_c, self._units)
        canvas.text(body.right - 16, y + 1, hi, font, TEXT, align=Align.RIGHT)
        canvas.text(body.right, y + 1, lo, font, COLD, align=Align.RIGHT)


PLUGIN = WeatherApp
