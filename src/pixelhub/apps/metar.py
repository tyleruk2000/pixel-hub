"""Airport weather: decoded METAR per station, a TAF summary page, raw METAR ticker.

Data from AviationWeather.gov. The status rule carries the flight category
(VFR green, MVFR blue, IFR red, LIFR magenta). Outside the US the FAA category
is marked ``IND`` (indicative). Not for flight planning.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.apps.native import PROFILES, RotatingPage, lettering, paper_time
from pixelhub.providers.aviationweather import (
    ATTRIBUTION,
    ATTRIBUTION_URL,
    ICAO_PATTERN,
    MAX_STATIONS,
    AviationWeatherReports,
    FlightCategory,
    Metar,
    StationReports,
    Taf,
    TafPeriod,
    Visibility,
)
from pixelhub.sdk import (
    RGB,
    Align,
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    Cell,
    Column,
    DataSubscription,
    Freshness,
    Rect,
    RenderContext,
    RenderProfile,
    Row,
    draw_data_notice,
    draw_frame,
    draw_notice,
    format_age,
    frame_layout,
    load_font,
)
from pixelhub.sdk.hires import Metrics, style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
)
from pixelhub.sdk.panels import HCol, grid, stack, value_tile
from pixelhub.sdk.panels import table as native_table
from pixelhub.sdk.screen import CAUTION, LABEL, STALE, TEXT, draw_ticker
from pixelhub.sdk.widgets import MISSING, draw_compass, draw_rows, draw_table, page_index

Units = Literal["metric", "imperial"]

CATEGORY_COLORS: dict[FlightCategory, RGB] = {
    FlightCategory.VFR: (40, 205, 90),
    FlightCategory.MVFR: (70, 130, 255),
    FlightCategory.IFR: (235, 45, 45),
    FlightCategory.LIFR: (220, 70, 220),
}
OLD_OBSERVATION = timedelta(minutes=90)
"""A METAR older than this is flagged in the header (most stations report hourly)."""
METRES_PER_SM = 1609.344
_ICAO = re.compile(ICAO_PATTERN)


class MetarConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stations: list[str] = Field(
        default_factory=list,
        max_length=MAX_STATIONS,
        description="ICAO airport codes, e.g. EGLL, KJFK (up to 10). They take turns.",
    )
    show_taf: bool = Field(default=True, description="A forecast (TAF) page after each METAR.")
    units: Units | None = Field(
        default=None,
        description="Visibility in metres and QNH in hPa (metric) or statute miles and "
        "inches (imperial). Empty follows Settings.",
    )
    page_seconds: int = Field(default=12, ge=4, le=300, description="Seconds per page.")
    ticker_speed: int = Field(
        default=16, ge=4, le=60, description="Speed of the scrolling raw METAR, pixels per second."
    )

    @field_validator("stations", mode="before")
    @classmethod
    def _split(cls, value: object) -> object:
        if isinstance(value, str):
            value = [part for part in value.replace(",", " ").split() if part]
        if isinstance(value, list):
            value = [str(v).strip().upper() for v in value]
            bad = [v for v in value if not _ICAO.fullmatch(v)]
            if bad:
                raise ValueError(f"not ICAO codes: {', '.join(bad)}")
            return list(dict.fromkeys(value))
        return value


# -- formatting ----------------------------------------------------------------------------


def wind_text(direction: int | None, variable: bool, speed: int | None, gust: int | None) -> str:  # noqa: FBT001
    if speed is None:
        return MISSING
    if speed == 0:
        return "CALM"
    head = "VRB" if variable or direction is None else f"{direction:03d}"
    gusts = f"G{gust}" if gust else ""
    return f"{head}/{speed}{gusts}KT"


def visibility_text(vis: Visibility | None, units: Units) -> str:
    if vis is None:
        return MISSING
    if units == "imperial":
        miles = vis.statute_miles
        text = f"{miles:g}" if miles >= 1 else f"{miles:.2f}".rstrip("0")
        return f"{text}SM{'+' if vis.plus else ''}"
    metres = vis.statute_miles * METRES_PER_SM
    if vis.plus or metres >= 9999:  # noqa: PLR2004
        return "10KM+"
    return f"{int(round(metres, -2)):d}M" if metres < 5000 else f"{metres / 1000:.0f}KM"  # noqa: PLR2004


def clouds_text(metar: Metar, limit: int = 2) -> str:
    if metar.cover == "CAVOK":
        return "CAVOK"
    layers = [c for c in metar.clouds if c.base_ft is not None]
    if not layers:
        return metar.cover or MISSING
    return " ".join(f"{c.cover}{(c.base_ft or 0) // 100:03d}" for c in layers[:limit])


def ceiling_text(clouds_ceiling: int | None) -> str:
    return "NONE" if clouds_ceiling is None else f"{clouds_ceiling}FT"


def temps_text(metar: Metar) -> str:
    def one(v: float | None) -> str:
        return MISSING if v is None else f"{round(v)}"

    return f"{one(metar.temperature_c)}/{one(metar.dewpoint_c)}°C"


def qnh_text(metar: Metar, units: Units) -> str:
    if metar.altimeter_hpa is None:
        return MISSING
    if units == "imperial":
        inhg = metar.altimeter_inhg or 0.0
        return f"A{math.floor(inhg * 100 + 0.5):04d} INHG"
    return f"Q{math.floor(metar.altimeter_hpa):04d} HPA"


def category_color(category: FlightCategory | None) -> RGB:
    return CATEGORY_COLORS[category] if category is not None else STALE


def change_text(period: TafPeriod) -> str:
    if period.change is None:
        return "BASE"
    if period.change == "PROB":
        return f"PROB{period.probability or ''}"
    if period.change == "TEMPO" and period.probability:
        return f"P{period.probability}TMP"
    return period.change


def short_change_text(period: TafPeriod) -> str:
    """At most five characters, for 64-px-wide tables."""
    text = change_text(period)
    return {"BECMG": "BCMG"}.get(text, text.replace("PROB", "PR").replace("TMP", "T"))[:5]


@dataclass(frozen=True, slots=True)
class _Page:
    station: str
    kind: Literal["metar", "taf"]
    sub: int = 0
    of: int = 1


class MetarApp(RotatingPage[MetarConfig]):
    manifest = AppManifest(
        profiles=PROFILES,
        id="metar",
        name="Airport weather",
        description="Decoded METAR and TAF for your airports, with flight categories.",
        icon="plane",
        icon_art=(
            "...#...",
            "...#...",
            "..###..",
            "#######",
            "...#...",
            "..###..",
            ".......",
        ),
        category=AppCategory.AVIATION,
        version="1.0.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        frame_interval=0.1,  # the raw METAR ticker scrolls
        required_providers=(AviationWeatherReports.id,),
        attribution=ATTRIBUTION,
        attribution_url=ATTRIBUTION_URL,
    )
    Config = MetarConfig

    def __init__(self, config: MetarConfig) -> None:
        super().__init__(config)
        self._reports: DataSubscription[StationReports] | None = None
        self._units: Units = config.units or "metric"

    async def start(self, ctx: AppContext) -> None:
        if self.config.stations:
            provider = AviationWeatherReports(self.config.stations, with_taf=self.config.show_taf)
            self._reports = ctx.subscribe(provider)

    async def stop(self) -> None:
        if self._reports is not None:
            self._reports.close()
            self._reports = None

    # -- view model --------------------------------------------------------------------

    def state(self) -> dict[str, Any]:
        snapshot = self._reports.snapshot if self._reports is not None else None
        stations: list[dict[str, Any]] = []
        for station in self.config.stations:
            metar = snapshot.value.metar(station) if snapshot else None
            taf = snapshot.value.taf(station) if snapshot and self.config.show_taf else None
            stations.append(
                {
                    "station": station,
                    "metar": None
                    if metar is None
                    else {
                        "name": metar.name,
                        "observed": metar.observed.isoformat(),
                        "category": metar.category,
                        "category_indicative": metar.category_indicative,
                        "category_computed": metar.category_computed,
                        "wind": wind_text(
                            metar.wind_direction, metar.wind_variable, metar.wind_kt, metar.gust_kt
                        ),
                        "visibility": visibility_text(metar.visibility, self._units),
                        "clouds": clouds_text(metar, limit=4),
                        "ceiling_ft": metar.ceiling_ft,
                        "temperature_c": metar.temperature_c,
                        "dewpoint_c": metar.dewpoint_c,
                        "altimeter_hpa": metar.altimeter_hpa,
                        "weather": metar.weather,
                        "raw": metar.raw,
                    },
                    "taf": None
                    if taf is None
                    else {
                        "issued": taf.issued.isoformat(),
                        "raw": taf.raw,
                        "periods": [
                            {
                                "start": p.start.isoformat(),
                                "end": p.end.isoformat(),
                                "change": change_text(p),
                                "category": p.category,
                            }
                            for p in taf.periods
                        ],
                    },
                }
            )
        return {
            "stations": stations,
            "attribution": ATTRIBUTION,
            "simulated": snapshot.simulated if snapshot else False,
            "fetched_at": snapshot.fetched_at.isoformat() if snapshot else None,
        }

    # -- pixels ------------------------------------------------------------------------

    def _taf_rows(self, height: int) -> int:
        compact = frame_layout(64, height).compact
        return 3 if compact else 4  # what one table page holds below its header

    def _pages(self, reports: StationReports | None, height: int) -> list[_Page]:
        pages: list[_Page] = []
        rows = self._taf_rows(height)
        for station in self.config.stations:
            pages.append(_Page(station, "metar"))
            taf = reports.taf(station) if reports else None
            if self.config.show_taf and taf is not None and taf.periods:
                count = math.ceil(len(taf.periods) / rows)
                pages.extend(_Page(station, "taf", i, count) for i in range(count))
        return pages

    def _native(self, canvas: Canvas, ctx: RenderContext) -> None:
        style = style_for(ctx)
        m = Metrics.of(canvas.width, canvas.height)
        if not self.config.stations:
            body = draw_page(canvas, ctx, style, title="Airport weather")
            draw_page_notice(
                canvas, style, body, "Add airports", ["Choose ICAO codes in Applications"]
            )
            return
        data = Freshness.of(self._reports, ctx.now)
        snap = self._reports.snapshot if self._reports else None
        reports = snap.value if snap else None
        pages = self._pages(reports, canvas.height)
        page = pages[self.page(ctx, self.config.page_seconds, len(pages))]
        metar = reports.metar(page.station) if reports else None
        taf = reports.taf(page.station) if reports and page.kind == "taf" else None
        units = self.config.units or ctx.preferences.units
        context = ""
        if taf:
            context = f"Issued {taf.issued:%d %b %H:%M}Z · {page.sub + 1}/{page.of}"
        elif metar:
            age = ctx.now - metar.observed
            old = "OLD · " if age > OLD_OBSERVATION else ""
            context = f"{old}{metar.observed:%d %b %H:%M}Z"
        body = draw_page(
            canvas,
            ctx,
            style,
            title=f"{page.station}  {page.kind.upper()}",
            context=context,
            footer="NOAA · Not for flight planning",
            data=data,
            updated=snap.fetched_at if snap else None,
        )
        if draw_page_data_notice(canvas, style, body, data):
            return
        if taf:
            n = self._taf_rows(canvas.height)
            periods = taf.periods[page.sub * n : (page.sub + 1) * n]
            rows = []
            for p in periods:
                row = [f"{p.start:%H}-{p.end:%H}", change_text(p)]
                if not m.tall:
                    row.extend([visibility_text(p.visibility, units), p.weather or "--"])
                row.append(p.category.value if p.category else "--")
                rows.append(row)
            cols = [HCol(1.0, title="UTC"), HCol(1.2, title="Change")]
            if not m.tall:
                cols.extend([HCol(1.2, title="Visibility"), HCol(1.0, title="Wx")])
            cols.append(HCol(0.9, Align.RIGHT, "Cat"))
            native_table(
                canvas, style, body, cols, rows, size=m.em, row_height=(body.height - 2 * m.em) // n
            )
            return
        if not metar:
            draw_page_notice(canvas, style, body, "No report", ["No recent METAR for this station"])
            return
        category = metar.category.value if metar.category else MISSING
        values = [
            (
                "Category · EST" if metar.category and metar.category_indicative else "Category",
                category,
            ),
            (
                "Wind",
                wind_text(metar.wind_direction, metar.wind_variable, metar.wind_kt, metar.gust_kt),
            ),
            ("Visibility", visibility_text(metar.visibility, units)),
            ("Cloud", clouds_text(metar)),
            ("Temp / dew", temps_text(metar)),
            ("Pressure", qnh_text(metar, units)),
        ]
        body, raw = stack(body, [1.0, m.em * (6 if m.tall else 2)], gap=m.gap)
        boxes = grid(body, 1 if m.tall else 3, 6 if m.tall else 2, gap=m.gap)
        for i, (box, (label, value)) in enumerate(zip(boxes, values, strict=True)):
            tone = style.signal(category_color(metar.category)) if not i else style.text
            value_tile(canvas, style, box, label, value, color=tone)
        lettering(
            canvas,
            style,
            raw,
            [metar.raw or MISSING],
            limit=m.em,
            align=Align.LEFT,
            color=style.muted,
        )

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is not RenderProfile.MATRIX:
            self._native(canvas, paper_time(ctx))
            apply_burn_in_shift(canvas, ctx)
            return
        self._units = self.config.units or ctx.preferences.units
        if not self.config.stations:
            body = draw_frame(canvas, ctx, title="METAR", rule=CAUTION)
            draw_notice(canvas, body, "ADD AIRPORTS", ["IN THE WEB UI", "APPLICATIONS"])
            return
        data = Freshness.of(self._reports, ctx.now)
        snapshot = self._reports.snapshot if self._reports is not None else None
        if snapshot is None:
            body = draw_frame(
                canvas, ctx, title="METAR", context=self.config.stations[0], data=data
            )
            draw_data_notice(canvas, body, data)
            return
        reports = snapshot.value
        pages = self._pages(reports, canvas.height)
        page = pages[page_index(ctx.now, self.config.page_seconds, len(pages))]
        if page.kind == "taf":
            taf = reports.taf(page.station)
            if taf is not None:
                self._draw_taf(canvas, ctx, taf, page, data)
                return
        metar = reports.metar(page.station)
        self._draw_metar(canvas, ctx, page.station, metar, data)

    def _draw_metar(
        self, canvas: Canvas, ctx: RenderContext, station: str, metar: Metar | None, data: Freshness
    ) -> None:
        if metar is None:
            body = draw_frame(canvas, ctx, title=station, context="METAR", data=data)
            draw_notice(canvas, body, "NO REPORT", ["NO RECENT METAR", "FOR THIS STATION"])
            return
        age = ctx.now - metar.observed
        context = f"{metar.observed:%H%M}Z {format_age(age)}"
        old = age > OLD_OBSERVATION
        layout = frame_layout(canvas.width, canvas.height)
        cat = metar.category
        units = self._units
        if layout.compact:
            label = cat.value if cat else MISSING
            if cat is not None and metar.category_indicative:
                label = f"{label} IND"
            body = draw_frame(
                canvas,
                ctx,
                title=station,
                context=label,
                rule=category_color(cat),
                data=data,
                context_color=category_color(cat),
            )
            tiny = load_font("4x6")
            rows = [
                Row(
                    "W",
                    wind_text(
                        metar.wind_direction, metar.wind_variable, metar.wind_kt, metar.gust_kt
                    ),
                ),
                Row("V", f"{visibility_text(metar.visibility, units)} {clouds_text(metar, 1)}"),
                Row("T", f"{temps_text(metar)} {qnh_text(metar, units).split()[0]}"),
            ]
            draw_rows(canvas, body, rows, label_font=tiny, value_font=tiny, row_height=8, gap=2)
            return
        body = draw_frame(
            canvas,
            ctx,
            title=f"{station} METAR",
            context=context,
            rule=category_color(cat),
            data=data,
            context_color=CAUTION if old else LABEL,
        )
        self._draw_metar_body(canvas, body, metar)
        # The raw report scrolls in the footer (unless the frame shows a stale marker).
        footer = layout.footer
        if footer is not None and data.age is not None and not data.state:
            area = footer if not data.simulated else Rect(footer.x, footer.y, footer.width - 18, 6)
            canvas.rect(area.x, area.y, area.width, area.height, (0, 0, 0), filled=True)
            draw_ticker(
                canvas,
                area,
                metar.raw,
                load_font("4x6"),
                LABEL,
                now=ctx.now,
                speed=self.config.ticker_speed,
            )

    def _draw_metar_body(self, canvas: Canvas, body: Rect, metar: Metar) -> None:
        units = self._units
        cat = metar.category
        tiny = load_font("4x6")
        badge = load_font("6x10")
        # Left: category badge and wind compass.
        left = Rect(body.x, body.y + 1, 30, body.height - 1)
        color = category_color(cat)
        canvas.rect(left.x, left.y, left.width, 11, color, filled=True)
        canvas.text(
            left.x + left.width // 2, left.y + 1, cat.value if cat else MISSING, badge, (0, 0, 0),
            align=Align.CENTER,
        )  # fmt: skip
        if cat is not None and metar.category_indicative:
            canvas.text(
                left.x + left.width // 2, left.y + 13, "IND", tiny, LABEL, align=Align.CENTER
            )
        direction = None if metar.wind_variable else metar.wind_direction
        calm = metar.wind_kt == 0
        draw_compass(
            canvas,
            left.x + left.width // 2,
            body.bottom - 10,
            9,
            None if calm else direction,
            color=TEXT if not calm else LABEL,
        )
        rows = [
            Row(
                "WIND",
                wind_text(metar.wind_direction, metar.wind_variable, metar.wind_kt, metar.gust_kt),
            ),
            Row("VIS", visibility_text(metar.visibility, units)),
            Row("SKY", clouds_text(metar)),
            Row("T/DP", temps_text(metar)),
            Row("QNH", qnh_text(metar, units)),
        ]
        if metar.weather:
            rows[1] = Row("VIS", f"{visibility_text(metar.visibility, units)} {metar.weather}")
        draw_rows(
            canvas,
            Rect(body.x + 36, body.y + 1, body.width - 36, body.height - 1),
            rows,
            label_font=tiny,
            value_font=load_font("5x8"),
            row_height=9,
            label_width=tiny.text_width("T/DP"),
            gap=4,
        )

    def _draw_taf(
        self, canvas: Canvas, ctx: RenderContext, taf: Taf, page: _Page, data: Freshness
    ) -> None:
        layout = frame_layout(canvas.width, canvas.height)
        prevailing = taf.periods[0].category if taf.periods else None
        context = f"{taf.issued:%d%H%M}Z" if not layout.compact else "TAF"
        if page.of > 1 and not layout.compact:
            context = f"{page.sub + 1}/{page.of} {context}"
        body = draw_frame(
            canvas,
            ctx,
            title=f"{taf.station} TAF" if not layout.compact else taf.station,
            context=context,
            rule=category_color(prevailing),
            footer=f"VALID {taf.valid_from:%d%H}-{taf.valid_to:%d%H}Z" if taf.periods else "",
            data=data,
        )
        rows_per_page = self._taf_rows(canvas.height)
        periods = taf.periods[page.sub * rows_per_page : (page.sub + 1) * rows_per_page]
        units = self._units
        font = load_font("4x6")
        if layout.compact:
            columns = [Column(20), Column(20), Column(0, Align.RIGHT)]
            rows: list[list[str | Cell | None]] = [
                [
                    f"{p.start:%H}-{p.end:%H}",
                    short_change_text(p),
                    Cell(p.category.value if p.category else None, category_color(p.category)),
                ]
                for p in periods
            ]
            draw_table(canvas, body, columns, rows, font=font, row_height=8, gap=2)
            return
        columns = [Column(22), Column(28), Column(22), Column(0, Align.RIGHT)]
        rows = [
            [
                f"{p.start:%H}-{p.end:%H}Z",
                change_text(p),
                visibility_text(p.visibility, units) if p.visibility else "",
                Cell(p.category.value if p.category else None, category_color(p.category)),
            ]
            for p in periods
        ]
        table = Rect(body.x, body.y, body.width, body.height)
        draw_table(
            canvas,
            table,
            columns,
            rows,
            font=font,
            row_height=8,
            header=["TIME", "GROUP", "VIS", "CAT"],
            gap=3,
        )


PLUGIN = MetarApp
