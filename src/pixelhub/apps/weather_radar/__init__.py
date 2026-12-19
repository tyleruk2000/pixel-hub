"""North-up radar with a coverage mask, frame time and local crosshair."""

from __future__ import annotations

import math
from typing import Any

from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict, Field

from pixelhub.apps.native import PROFILES, MinutePage
from pixelhub.providers.rainviewer import ATTRIBUTION, LINK, SIZE, RadarTile, RainViewer
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    DataState,
    DataSubscription,
    Freshness,
    Rect,
    RenderContext,
    RenderProfile,
    UpdateContext,
    draw_data_notice,
    draw_frame,
    draw_notice,
    load_font,
)
from pixelhub.sdk.hires import Metrics, style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    clock_text,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
)
from pixelhub.sdk.panels import stack, value_tile
from pixelhub.sdk.screen import CAUTION, LABEL, TEXT, fit_text

MAX_LAT = 85


class WeatherRadarConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    zoom: int = Field(
        default=7,
        ge=4,
        le=7,
        description="7 is closest. Lower numbers show a wider area around your Settings location.",
    )


def _plot(canvas: Canvas, box: Rect, tile: RadarTile, *, paper: bool) -> None:
    size = min(box.width, box.height)
    if size < 1:
        return
    source = Image.frombytes("RGBA", (SIZE, SIZE), tile.pixels)
    mask = Image.frombytes("L", (SIZE, SIZE), tile.mask)
    image = Image.new("RGB", (size, size), "white" if paper else "#06111c")
    pen = ImageDraw.Draw(image)
    if tile.coverage_percent < 100:  # noqa: PLR2004
        stripes = image.copy()
        hatch = ImageDraw.Draw(stripes)
        for x in range(-size, size, 6):
            hatch.line((x, 0, x + size, size), fill="black" if paper else "#766951")
        image = Image.composite(image, stripes, mask.resize(image.size, Image.Resampling.NEAREST))
        pen = ImageDraw.Draw(image)
    mid = size // 2
    ring = "black" if paper else "#284253"
    for radius in (mid // 2, mid - 1):
        pen.ellipse((mid - radius, mid - radius, mid + radius, mid + radius), outline=ring)
    if paper:
        alpha = source.getchannel("A").point(lambda a: 255 if a else 0)
        image.paste("black", (0, 0, size, size), alpha.resize(image.size, Image.Resampling.NEAREST))
    else:
        scaled = source.resize(
            image.size, Image.Resampling.BOX if size < SIZE else Image.Resampling.NEAREST
        )
        image.paste(scaled, (0, 0), scaled)
    arm = max(2, size // 25)
    for width, color in [(3, "black"), (1, "white")]:
        pen.line((mid - arm, mid, mid + arm, mid), fill=color, width=width)
        pen.line((mid, mid - arm, mid, mid + arm), fill=color, width=width)
    canvas.image.paste(image, (box.x + (box.width - size) // 2, box.y + (box.height - size) // 2))


def _percent(n: float | None) -> str:
    if n is None:
        return "--"
    if 0 < n < 1:
        return "<1%"
    return f"{int(n)}%"


class WeatherRadarApp(MinutePage[WeatherRadarConfig]):
    manifest = AppManifest(
        id="weather_radar",
        name="Weather radar",
        category=AppCategory.WEATHER,
        description="Latest radar echoes around your Settings location. "
        "RainViewer for personal or educational use only.",
        version="1.0.0",
        author="PixelHub",
        profiles=PROFILES,
        min_width=64,
        min_height=32,
        icon_art=("..###..", ".#...#.", "#...#.#", "#..#..#", "#.....#", ".#...#.", "..###.."),
        frame_interval=60,
        refresh_interval=60,
        required_providers=(RainViewer.id,),
        attribution=ATTRIBUTION,
        attribution_url=LINK,
    )
    Config = WeatherRadarConfig

    def __init__(self, config: WeatherRadarConfig) -> None:
        super().__init__(config)
        self._sub: DataSubscription[RadarTile] | None = None
        self._place = ""
        self._notice = ""
        self._width = 0.0
        self._old = False

    async def start(self, ctx: AppContext) -> None:
        loc = ctx.preferences.location
        if loc is None or abs(loc.latitude) > MAX_LAT:
            self._notice = "Set location" if not loc else "Outside map"
            return
        self._notice = ""
        self._place = loc.name or f"{loc.latitude:.2f}, {loc.longitude:.2f}"
        provider = RainViewer(loc.latitude, loc.longitude, self.config.zoom)
        self._width = 40075 * math.cos(math.radians(provider.latitude)) / (2**provider.zoom)
        self._sub = ctx.subscribe(provider)

    async def stop(self) -> None:
        if self._sub:
            self._sub.close()
            self._sub = None
        self._old = False
        self._place = ""

    async def update(self, ctx: UpdateContext) -> None:
        snap = self._sub.snapshot if self._sub else None
        self._old = bool(snap and ctx.now - snap.value.time > RainViewer.stale_after)

    def state(self) -> dict[str, Any]:
        snap = self._sub.snapshot if self._sub else None
        return {
            "location": self._place or None,
            "frame_at": snap.value.time.isoformat() if snap else None,
            "fetched_at": snap.fetched_at.isoformat() if snap else None,
            "simulated": bool(snap and snap.simulated),
            "stale": self._old or bool(self._sub and self._sub.status().stale),
            "echo_percent": snap.value.echo_percent if snap else None,
            "coverage_percent": snap.value.coverage_percent if snap else None,
            "attribution": ATTRIBUTION,
            "attribution_url": LINK,
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        snap = self._sub.snapshot if self._sub else None
        tile = snap.value if snap else None
        data = Freshness.of(self._sub, ctx.now)
        if tile and ctx.now - tile.time > RainViewer.stale_after:
            data = Freshness(DataState.STALE, ctx.now - tile.time, data.simulated)
        notice = "No coverage" if tile and tile.echo_percent is None else self._notice
        if ctx.profile is RenderProfile.MATRIX:
            body = draw_frame(
                canvas,
                ctx,
                title="RADAR",
                context=self._place.upper(),
                footer="RainViewer",
                data=data,
            )
            if notice:
                draw_notice(canvas, body, notice.upper(), ["CHECK SETTINGS"])
            elif tile is None:
                draw_data_notice(canvas, body, data)
            else:
                self._led(canvas, ctx, body, tile)
            return
        style = style_for(ctx)
        body = draw_page(
            canvas,
            ctx,
            style,
            title="Weather radar",
            context=self._place,
            footer="RainViewer",
            data=data,
            updated=snap.fetched_at if snap else None,
        )
        if notice:
            draw_page_notice(canvas, style, body, notice, ["Check your location in Settings"])
        elif tile is None:
            draw_page_data_notice(canvas, style, body, data)
        else:
            m = Metrics.of(canvas.width, canvas.height)
            tall = body.height > body.width
            edge = min(body.width, body.height, int(0.6 * max(body.width, body.height)))
            chart, details = stack(body, [edge, 1.0], gap=m.gap, vertical=tall)
            _plot(canvas, chart, tile, paper=style.eink)
            first, last = stack(
                details, [1.0, 1.0], gap=m.gap, vertical=details.width < details.height * 2
            )
            value_tile(
                canvas,
                style,
                first,
                "Radar echoes",
                _percent(tile.echo_percent),
                sub=f"Coverage {_percent(tile.coverage_percent)}",
            )
            value_tile(
                canvas,
                style,
                last,
                "Frame",
                clock_text(tile.time, ctx),
                sub=f"North up  ·  {self._span(ctx)} wide",
            )
        apply_burn_in_shift(canvas, ctx)

    def _span(self, ctx: RenderContext) -> str:
        if ctx.preferences.units == "imperial":
            return f"EST {self._width / 1.609344:.0f} mi"
        return f"EST {self._width:.0f} km"

    def _led(self, canvas: Canvas, ctx: RenderContext, body: Rect, tile: RadarTile) -> None:
        chart, text = body.columns([min(body.height, body.width // 2), 0], gap=3)
        _plot(canvas, chart, tile, paper=False)
        font = load_font("4x6")
        lines = [
            ("ECHO", LABEL),
            (_percent(tile.echo_percent), TEXT),
            (clock_text(tile.time, ctx).upper(), CAUTION),
        ]
        if text.height >= 4 * font.line_height + 6 and text.width >= font.text_width("EST 1000 KM"):
            lines.append((self._span(ctx).upper(), LABEL))
        for row, (label, ink) in zip(text.rows(len(lines)), lines, strict=True):
            canvas.text(
                row.x,
                row.y + (row.height - font.line_height) // 2,
                fit_text(label, font, row.width),
                font,
                ink,
            )
