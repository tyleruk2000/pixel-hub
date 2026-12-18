"""One location's modelled air quality and pollutant concentrations."""

from __future__ import annotations

from bisect import bisect_left
from datetime import datetime, timedelta
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pixelhub.providers.air_quality import ATTRIBUTION, ATTRIBUTION_URL, AirQuality, AirReading
from pixelhub.sdk import (
    Align,
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    DataSubscription,
    Freshness,
    Location,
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
from pixelhub.sdk.screen import ALERT, CAUTION, GOOD, LABEL, TEXT, WIDE_MARGIN_MIN_WIDTH, fit_text

_BANDS = {
    "EU": (
        (20, 40, 60, 80, 100),
        ("Good", "Fair", "Moderate", "Poor", "Very poor", "Extremely poor"),
    ),
    "US": (
        (50, 100, 150, 200, 300),
        (
            "Good",
            "Moderate",
            "Unhealthy for sensitive groups",
            "Unhealthy",
            "Very unhealthy",
            "Hazardous",
        ),
    ),
}
_TONES = (GOOD, GOOD, CAUTION, ALERT, ALERT, ALERT)
_COMPACT = {"Unhealthy for sensitive groups": "Sensitive", "Extremely poor": "Ext. poor"}


class AirQualityConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index: Literal["EU", "US"] = Field(
        default="EU", description="European or United States air quality index."
    )
    location_name: str | None = Field(default=None, max_length=24)
    latitude: float | None = Field(
        default=None,
        ge=-90,
        le=90,
        description="Enter both coordinates or leave both empty to follow Settings.",
    )
    longitude: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def both_coordinates(self) -> Self:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Give both latitude and longitude, or neither")
        return self


def band(index: str, score: int | None) -> str:
    limits, labels = _BANDS[index]
    return labels[bisect_left(limits, score)] if score is not None else "--"


def _pollutants(value: AirReading) -> tuple[tuple[str, float | None], ...]:
    return (
        ("PM2.5", value.pm2_5),
        ("PM10", value.pm10),
        ("NO2", value.nitrogen_dioxide),
        ("O3", value.ozone),
    )


def _value(value: float | None) -> str:
    return "--" if value is None else f"{value:.1f}"


class AirQualityApp(AppPlugin[AirQualityConfig]):
    manifest = AppManifest(
        id="air_quality",
        name="Air quality",
        description="EU or US air quality estimates. Open-Meteo, non-commercial use only.",
        category=AppCategory.WEATHER,
        version="1.0.0",
        author="PixelHub",
        icon_art=(".....#.", ".....#.", ".#####.", ".......", "#######", ".......", "..###.."),
        min_width=64,
        min_height=32,
        frame_interval=60.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        required_providers=(AirQuality.id,),
        attribution=ATTRIBUTION,
        attribution_url=ATTRIBUTION_URL,
    )
    Config = AirQualityConfig

    def __init__(self, config: AirQualityConfig) -> None:
        super().__init__(config)
        self._sub: DataSubscription[AirReading] | None = None
        self._place = ""

    async def start(self, ctx: AppContext) -> None:
        config = self.config
        loc = ctx.preferences.location
        if config.latitude is not None and config.longitude is not None:
            loc = Location("", config.latitude, config.longitude)
        if loc is not None:
            self._place = (
                config.location_name or loc.name or f"{loc.latitude:.2f}, {loc.longitude:.2f}"
            )
            self._sub = ctx.subscribe(AirQuality(loc.latitude, loc.longitude))

    async def stop(self) -> None:
        if self._sub:
            self._sub.close()
            self._sub = None
        self._place = ""

    def _score(self, reading: AirReading | None) -> int | None:
        if reading is None:
            return None
        return reading.european_aqi if self.config.index == "EU" else reading.us_aqi

    def state(self) -> dict[str, Any]:
        snap = self._sub.snapshot if self._sub else None
        score = self._score(snap.value if snap else None)
        return {
            "location": self._place or None,
            "index": self.config.index,
            "aqi": score,
            "band": band(self.config.index, score),
            "estimated": True,
            "simulated": bool(snap and snap.simulated),
            "stale": bool(self._sub and self._sub.status().stale),
            "fetched_at": snap.fetched_at.isoformat() if snap else None,
            "attribution": ATTRIBUTION,
            "attribution_url": ATTRIBUTION_URL,
            "units": "µg/m³",
            **(snap.value.model_dump(mode="json") if snap else {}),
        }

    def next_change(self, ctx: RenderContext) -> datetime:
        snap = self._sub.snapshot if self._sub else None
        due = snap.fetched_at + AirQuality.refresh_interval if snap else ctx.now
        return due if due > ctx.now else ctx.now + timedelta(minutes=1)

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        snap = self._sub.snapshot if self._sub else None
        data = Freshness.of(self._sub, ctx.now)
        if ctx.profile is RenderProfile.MATRIX:
            body = draw_frame(
                canvas,
                ctx,
                title=f"{self.config.index} EST"
                if frame_layout(canvas.width, canvas.height).compact
                else f"{self.config.index} AQI EST",
                context=self._place.upper(),
                footer="CAMS ENSEMBLE/Open-Meteo" if canvas.width >= WIDE_MARGIN_MIN_WIDTH else "",
                data=data,
            )
            if not self._sub:
                draw_notice(canvas, body, "SET LOCATION", ["IN SETTINGS"])
            elif snap is None:
                draw_data_notice(canvas, body, data)
            else:
                self._matrix(canvas, body, snap.value)
            return
        style = style_for(ctx)
        tall = canvas.height > canvas.width
        body = draw_page(
            canvas,
            ctx,
            style,
            title="Air quality",
            context=self._place,
            footer="" if tall else "CAMS ENSEMBLE / Open-Meteo",
            data=data,
            updated=snap.fetched_at if snap else None,
        )
        if not self._sub:
            draw_page_notice(canvas, style, body, "Set location", ["Open Settings"])
        elif snap is None:
            draw_page_data_notice(canvas, style, body, data)
        else:
            if tall:
                label = Metrics.of(canvas.width, canvas.height).label_for(style)
                draw_fitted(
                    canvas,
                    style,
                    canvas.width // 2,
                    body.bottom - 2,
                    "CAMS ENSEMBLE / Open-Meteo",
                    width=body.width,
                    size=label,
                    align=Align.CENTER,
                    color=style.muted,
                )
                body = Rect(body.x, body.y, body.width, body.height - label * 2)
            self._page(canvas, body, style, snap.value)
        apply_burn_in_shift(canvas, ctx)

    def _matrix(self, canvas: Canvas, body: Rect, reading: AirReading) -> None:
        score = self._score(reading)
        caption = band(self.config.index, score)
        number = "--" if score is None else str(score)
        tone = TEXT if score is None else _TONES[bisect_left(_BANDS[self.config.index][0], score)]
        compact = (
            frame_layout(canvas.width, canvas.height).compact
            or canvas.width < WIDE_MARGIN_MIN_WIDTH
        )
        small = load_font("4x6")
        hero = load_font("6x10" if compact else "10x20")
        if compact:
            offset = (body.height - 24) // 2
            canvas.text(canvas.width // 2, body.y + offset, number, hero, tone, align=Align.CENTER)
            title = _COMPACT.get(caption, caption).upper()
            canvas.text(
                canvas.width // 2, body.y + offset + 10, title, small, TEXT, align=Align.CENTER
            )
            canvas.text(
                canvas.width // 2,
                body.bottom - 6,
                "CAMS/Open-Meteo",
                small,
                LABEL,
                align=Align.CENTER,
            )
            return
        left, right = body.columns([body.width // 2, 0], gap=3)
        center = left.x + left.width // 2
        canvas.text(center, body.y + 3, number, hero, tone, align=Align.CENTER)
        label = _COMPACT.get(caption, caption).upper()
        canvas.text(
            center, body.y + 24, fit_text(label, small, left.width), small, TEXT, align=Align.CENTER
        )
        canvas.text(center, body.bottom - 8, "UG/M3", small, LABEL, align=Align.CENTER)
        for row, (name, n) in zip(right.rows(4), _pollutants(reading), strict=True):
            canvas.text(row.x, row.y + 3, name, small, LABEL)
            canvas.text(row.right, row.y + 3, _value(n), small, TEXT, align=Align.RIGHT)

    def _page(self, canvas: Canvas, body: Rect, style: Style, reading: AirReading) -> None:
        metrics = Metrics.of(canvas.width, canvas.height)
        if body.height > body.width:
            hero, table = body.rows(2, gap=metrics.gap)
        else:
            hero, table = body.columns([body.width * 2 // 5, 0], gap=metrics.gap * 2)
        score = self._score(reading)
        number = "--" if score is None else str(score)
        cx = hero.x + hero.width // 2
        label = metrics.label_for(style)
        size = fit_size(number, hero.width, max_size=round(hero.height * 0.67), weight="semibold")
        tone = (
            style.text
            if score is None
            else style.signal(_TONES[bisect_left(_BANDS[self.config.index][0], score)])
        )
        draw_text(
            canvas,
            style,
            cx,
            hero.y + cap(label) + 2,
            f"{self.config.index} AQI   EST",
            size=label,
            color=style.muted,
            align=Align.CENTER,
        )
        draw_text(
            canvas,
            style,
            cx,
            hero.y + (hero.height + cap(size)) // 2,
            number,
            size=size,
            color=tone,
            weight="semibold",
            align=Align.CENTER,
        )
        draw_fitted(
            canvas,
            style,
            cx,
            hero.bottom - 3,
            band(self.config.index, score),
            width=hero.width,
            size=round(metrics.em * 1.3),
            weight="semibold",
            align=Align.CENTER,
        )
        for row, (name, n) in zip(table.rows(4), _pollutants(reading), strict=True):
            size = fit_size(
                f"PM2.5   {_value(n)} µg/m³",
                row.width,
                max_size=min(round(metrics.em * 1.5), round(row.height * 0.65)),
                weight="semibold",
            )
            y = row.y + (row.height + cap(size)) // 2
            draw_text(canvas, style, row.x, y, name, size=size, color=style.muted)
            draw_text(
                canvas,
                style,
                row.right,
                y,
                f"{_value(n)} µg/m³",
                size=size,
                weight="semibold",
                align=Align.RIGHT,
            )
            if row.bottom < table.bottom:
                canvas.hline(row.x, row.bottom, row.width, style.border)
