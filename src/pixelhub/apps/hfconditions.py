"""Amateur radio HF conditions from NOAA SWPC space weather.

Shows solar flux (SFI), planetary K and A indices and the geomagnetic state,
plus an **estimate** of HF band conditions by day and night. The estimate is a
simple documented heuristic (``pixelhub.providers.swpc.estimate_band``), not
measured propagation, and is labelled ``EST`` on screen. A second page shows
the last 24 hours of Kp and the NOAA R/S/G scales.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.apps import hf_hires as hires
from pixelhub.providers.swpc import (
    ATTRIBUTION,
    ATTRIBUTION_URL,
    BANDS,
    CONDITION_NAMES,
    FAIR,
    GOOD,
    SpaceWeather,
    SpaceWeatherProvider,
    estimate_band,
    geomagnetic_state,
    is_daytime,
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
    Rect,
    RenderContext,
    RenderProfile,
    draw_data_notice,
    draw_frame,
    frame_layout,
    load_font,
)
from pixelhub.sdk.hires import style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page, draw_page_data_notice
from pixelhub.sdk.screen import ALERT, BAND, CAUTION, FAINT, LABEL, TEXT
from pixelhub.sdk.screen import GOOD as GREEN
from pixelhub.sdk.widgets import MISSING, draw_bars, page_index

Band = Literal["80-40", "30-20", "17-15", "12-10"]
UNSETTLED: RGB = (200, 210, 60)
CONDITION_COLORS: dict[int, RGB] = {0: ALERT, FAIR: CAUTION, GOOD: GREEN}
CALLSIGN_PATTERN = r"^[A-Z0-9/]{3,12}$"


def _all_bands() -> list[Band]:
    return ["80-40", "30-20", "17-15", "12-10"]


class HfConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    callsign: str | None = Field(
        default=None,
        max_length=12,
        pattern=CALLSIGN_PATTERN,
        description="Your callsign, shown in the header (optional).",
    )
    bands: list[Band] = Field(
        default_factory=_all_bands,
        min_length=1,
        description="Band groups (metres) to estimate.",
        json_schema_extra={"uniqueItems": True},
    )
    show_space_weather: bool = Field(
        default=True, description="A second page with 24 hours of Kp and the NOAA scales."
    )
    page_seconds: int = Field(default=10, ge=3, le=300, description="Seconds per page.")

    @field_validator("callsign", mode="before")
    @classmethod
    def _upper(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip().upper()
            return value or None
        return value

    @field_validator("bands")
    @classmethod
    def _ordered(cls, value: list[Band]) -> list[Band]:
        return sorted(set(value), key=BANDS.index)


def kp_color(kp: float | None) -> RGB:
    if kp is None:
        return FAINT
    if kp < 3:  # noqa: PLR2004
        return GREEN
    if kp < 4:  # noqa: PLR2004
        return UNSETTLED
    if kp < 5:  # noqa: PLR2004
        return CAUTION
    return ALERT


def sfi_color(sfi: float | None) -> RGB:
    if sfi is None:
        return FAINT
    if sfi >= 150:  # noqa: PLR2004
        return GREEN
    if sfi >= 100:  # noqa: PLR2004
        return UNSETTLED
    if sfi >= 80:  # noqa: PLR2004
        return CAUTION
    return ALERT


def a_color(a: int | None) -> RGB:
    if a is None:
        return FAINT
    if a < 8:  # noqa: PLR2004
        return GREEN
    if a < 16:  # noqa: PLR2004
        return UNSETTLED
    if a < 30:  # noqa: PLR2004
        return CAUTION
    return ALERT


def scale_color(level: int | None) -> RGB:
    if level is None:
        return FAINT
    return GREEN if level == 0 else CAUTION if level <= 2 else ALERT  # noqa: PLR2004


def fmt(value: float | None, digits: int = 0) -> str:
    if value is None:
        return MISSING
    return f"{value:.{digits}f}"


class HfConditionsApp(AppPlugin[HfConfig]):
    manifest = AppManifest(
        id="hf-conditions",
        name="HF conditions",
        description="Solar flux, K and A indices and estimated HF band conditions from NOAA.",
        icon="radio",
        icon_art=(
            "#.....#",
            ".#...#.",
            "..#.#..",
            "...#...",
            "...#...",
            "..###..",
            ".#####.",
        ),
        category=AppCategory.RADIO_SPACE,
        version="1.0.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        frame_interval=1.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd"),
        required_providers=(SpaceWeatherProvider.id,),
        attribution=ATTRIBUTION,
        attribution_url=ATTRIBUTION_URL,
    )
    Config = HfConfig

    def __init__(self, config: HfConfig) -> None:
        super().__init__(config)
        self._space: DataSubscription[SpaceWeather] | None = None
        self._location: Location | None = None

    async def start(self, ctx: AppContext) -> None:
        self._location = ctx.preferences.location
        self._space = ctx.subscribe(SpaceWeatherProvider())

    async def stop(self) -> None:
        if self._space is not None:
            self._space.close()
            self._space = None

    def _daytime(self, now: datetime) -> bool | None:
        loc = self._location
        return None if loc is None else is_daytime(loc.latitude, loc.longitude, now)

    def _estimates(self, sw: SpaceWeather) -> dict[str, tuple[int | None, int | None]]:
        return {
            band: (
                estimate_band(band, sw.sfi, sw.kp, sw.r_scale, day=True),
                estimate_band(band, sw.sfi, sw.kp, sw.r_scale, day=False),
            )
            for band in self.config.bands
        }

    def state(self) -> dict[str, Any]:
        snapshot = self._space.snapshot if self._space is not None else None
        base: dict[str, Any] = {
            "callsign": self.config.callsign,
            "attribution": ATTRIBUTION,
            "simulated": snapshot.simulated if snapshot else False,
            "fetched_at": snapshot.fetched_at.isoformat() if snapshot else None,
            "bands_are_estimates": True,
        }
        if snapshot is None:
            return {**base, "space_weather": None, "bands": []}
        sw = snapshot.value

        def name(level: int | None) -> str | None:
            return None if level is None else CONDITION_NAMES[level]

        return {
            **base,
            "space_weather": {
                "sfi": sw.sfi,
                "kp": sw.kp,
                "a_index": sw.a_index,
                "geomagnetic": geomagnetic_state(sw.kp),
                "scales": {"R": sw.r_scale, "S": sw.s_scale, "G": sw.g_scale},
                "xray_class": sw.xray_class,
                "flare_class": sw.flare_class,
                "kp_history": [{"time": p.time.isoformat(), "kp": p.kp} for p in sw.kp_history],
            },
            "bands": [
                {"band": band, "day": name(day), "night": name(night)}
                for band, (day, night) in self._estimates(sw).items()
            ],
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is not RenderProfile.MATRIX:
            self._render_hires(canvas, ctx)
            apply_burn_in_shift(canvas, ctx)
            return
        data = Freshness.of(self._space, ctx.now)
        snapshot = self._space.snapshot if self._space is not None else None
        compact = frame_layout(canvas.width, canvas.height).compact
        pages = ["bands", "space"] if self.config.show_space_weather else ["bands"]
        page = pages[page_index(ctx.now, self.config.page_seconds, len(pages))]
        sw = snapshot.value if snapshot is not None else None
        rule = kp_color(sw.kp) if sw is not None else LABEL
        context = self.config.callsign or "NOAA SWPC"
        if page == "bands":
            title = "HF EST" if compact else "HF CONDITIONS"
            footer = self._footer(sw) if sw is not None else ""
        else:
            title = "SPACE WX"
            footer = "KP LAST 24 HOURS"
        if compact and page == "bands":
            context = "DAY/NGT"  # names the two columns; no room for a header row
        body = draw_frame(
            canvas, ctx, title=title, context=context, rule=rule, footer=footer, data=data
        )
        if sw is None:
            draw_data_notice(canvas, body, data)
            return
        if page == "bands":
            self._draw_bands(canvas, body, sw, ctx.now, compact=compact)
        else:
            self._draw_space(canvas, body, sw, compact=compact)

    def _render_hires(self, canvas: Canvas, ctx: RenderContext) -> None:
        """Everything on one page (``hf_hires``)."""
        style = style_for(ctx)
        data = Freshness.of(self._space, ctx.now)
        snapshot = self._space.snapshot if self._space is not None else None
        body = draw_page(
            canvas,
            ctx,
            style,
            title="HF conditions",
            context=self.config.callsign or "NOAA SWPC",
            footer="Space weather: NOAA SWPC · bands are an estimate",
            data=data,
            updated=snapshot.fetched_at if snapshot else None,
            status=kp_color(snapshot.value.kp) if snapshot else None,
        )
        if snapshot is None:
            draw_page_data_notice(canvas, style, body, data)
            return
        hires.draw(canvas, style, body, self._view(snapshot.value, ctx.now))

    def _view(self, sw: SpaceWeather, now: datetime) -> hires.HfView:
        return hires.HfView(
            readings=(
                hires.Reading("Solar flux", sw.sfi, fmt(sw.sfi), sfi_color(sw.sfi), (60.0, 250.0)),
                hires.Reading("K index", sw.kp, fmt(sw.kp, 1), kp_color(sw.kp), (0.0, 9.0)),
                hires.Reading(
                    "A index",
                    None if sw.a_index is None else float(sw.a_index),
                    fmt(sw.a_index),
                    a_color(sw.a_index),
                    (0.0, 50.0),
                ),
            ),
            scales=tuple(
                (letter, level, scale_color(level))
                for letter, level in (("R", sw.r_scale), ("S", sw.s_scale), ("G", sw.g_scale))
            ),
            bands=tuple((band, day, night) for band, (day, night) in self._estimates(sw).items()),
            daytime=self._daytime(now),
            kp_history=tuple((p.kp, kp_color(p.kp)) for p in sw.kp_history if p.kp is not None),
            geomagnetic=geomagnetic_state(sw.kp),
            xray=sw.xray_class,
        )

    @staticmethod
    def _footer(sw: SpaceWeather) -> str:
        geo = geomagnetic_state(sw.kp) or MISSING
        return f"GEO {geo}  XRAY {sw.xray_class or MISSING}"

    def _draw_readouts(self, canvas: Canvas, rect: Rect, sw: SpaceWeather) -> None:
        tiny = load_font("4x6")
        small = load_font("5x8")
        items = (
            ("SFI", fmt(sw.sfi), sfi_color(sw.sfi)),
            ("K", fmt(sw.kp, 1), kp_color(sw.kp)),
            ("A", fmt(sw.a_index), a_color(sw.a_index)),
        )
        width = rect.width // len(items)
        for i, (label, value, color) in enumerate(items):
            x = rect.x + i * width
            x += canvas.text(x, rect.y + 2, label, tiny, LABEL) + 3
            canvas.text(x, rect.y, value, small, color)

    def _draw_bands(
        self, canvas: Canvas, body: Rect, sw: SpaceWeather, now: datetime, *, compact: bool
    ) -> None:
        tiny = load_font("4x6")
        daytime = self._daytime(now)
        estimates = self._estimates(sw)
        y = body.y
        if not compact:
            self._draw_readouts(canvas, Rect(body.x + 1, body.y + 1, body.width - 1, 8), sw)
            y = body.y + 11
        band_w = 24 if not compact else 22
        col_w = (body.width - band_w) // 2
        cols = (body.x + band_w + col_w // 2, body.x + band_w + col_w + col_w // 2)
        row_h = 7 if not compact else 6
        if not compact:
            canvas.text(body.x + 1, y, "EST", tiny, CAUTION)
            for i, label in enumerate(("DAY", "NIGHT")):
                now_col = daytime is not None and daytime == (i == 0)
                canvas.text(cols[i], y, label, tiny, TEXT if now_col else LABEL, align=Align.CENTER)
                if now_col:
                    w = tiny.text_width(label)
                    canvas.hline(cols[i] - w // 2, y + 6, w - 1, TEXT)
            y += row_h + 1
        for r, (band, levels) in enumerate(estimates.items()):
            if y + row_h > body.bottom + 1:
                break
            if r % 2 == 1 and not compact:
                canvas.rect(body.x, y - 1, body.width, row_h, BAND, filled=True)
            canvas.text(body.x + 1, y, band, tiny, LABEL)
            for i, level in enumerate(levels):
                text = MISSING if level is None else CONDITION_NAMES[level]
                color = FAINT if level is None else CONDITION_COLORS[level]
                canvas.text(cols[i], y, text, tiny, color, align=Align.CENTER)
            y += row_h

    def _draw_space(self, canvas: Canvas, body: Rect, sw: SpaceWeather, *, compact: bool) -> None:
        tiny = load_font("4x6")
        small = load_font("5x8")
        history = list(sw.kp_history)
        values: list[float | None] = [p.kp for p in history]
        colors = [kp_color(p.kp) for p in history] or [FAINT]
        chart_w = 54 if not compact else 30
        chart = Rect(body.x + 1, body.y + 2, chart_w, body.height - (10 if not compact else 3))
        # Grid lines at Kp 3, 5 and 9 so bar heights read against a scale.
        for level in (5, 9):
            y = chart.bottom - 1 - round(level / 9 * (chart.height - 1))
            for x in range(chart.x, chart.right, 2):
                canvas.pixel(x, y, FAINT)
        if values:
            draw_bars(canvas, chart, values, colors, hi=9.0, gap=1)
        canvas.hline(chart.x, chart.bottom, chart.width, LABEL)
        if not compact:
            canvas.text(chart.x, chart.bottom + 2, "-24H", tiny, LABEL)
            canvas.text(chart.right, chart.bottom + 2, "NOW", tiny, LABEL, align=Align.RIGHT)
        x0 = chart.right + (8 if not compact else 3)
        if compact:
            canvas.text(x0, body.y + 1, f"K{fmt(sw.kp, 1)}", tiny, kp_color(sw.kp))
            canvas.text(x0, body.y + 9, f"A{fmt(sw.a_index)}", tiny, a_color(sw.a_index))
            scales = f"G{fmt(sw.g_scale)}"
            canvas.text(x0, body.y + 17, scales, tiny, scale_color(sw.g_scale))
            return
        y = body.y + 1
        for letter, scale, label in (
            ("R", sw.r_scale, "RADIO"),
            ("S", sw.s_scale, "RADIATION"),
            ("G", sw.g_scale, "GEOMAG"),
        ):
            color = scale_color(scale)
            canvas.text(x0, y, f"{letter}{fmt(scale)}", small, color)
            canvas.text(x0 + 14, y + 1, label, tiny, LABEL)
            y += 10
        canvas.text(x0, y + 1, "FLARE", tiny, LABEL)
        canvas.text(x0 + 24, y, sw.flare_class or MISSING, small, TEXT)


PLUGIN = HfConditionsApp
