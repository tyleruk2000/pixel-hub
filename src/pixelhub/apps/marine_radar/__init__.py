"""A north-up plot of recent AIS reports from an owner's receiver."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from PIL import ImageDraw
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue, ValidationError

from pixelhub.apps.native import PROFILES, MinutePage
from pixelhub.providers.geo import KM_PER_NM, bearing_deg, compass_point, distance_km
from pixelhub.sdk import (
    Align,
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    DataState,
    DataSubscription,
    Freshness,
    Location,
    Rect,
    RenderContext,
    RenderProfile,
    UpdateContext,
    draw_data_notice,
    draw_frame,
    draw_notice,
    load_font,
)
from pixelhub.sdk.charts import Polar, polar_grid
from pixelhub.sdk.hires import Metrics, Style, style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
)
from pixelhub.sdk.panels import HCell, HCol, stack, table
from pixelhub.sdk.screen import CAUTION, GOOD, LABEL, TEXT, WIDE_MARGIN_MIN_WIDTH, fit_text
from pixelhub.sdk.sources import (
    CUSTOM_FILE,
    CUSTOM_HTTP,
    SOURCE_ID_PATTERN,
    WEBHOOK,
    CustomSourceRef,
)
from pixelhub.sdk.vector import Pen, polar

MAX_AGE = timedelta(minutes=10)
MAX_ROWS = 512


class MarineRadarConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(
        default="ais",
        pattern=SOURCE_ID_PATTERN,
        title="Custom source ID",
        description="Saved HTTP JSON, file or webhook source with AIS-catcher v1 vessel data. "
        "Set your location in Settings.",
    )
    radius_nm: int = Field(default=20, ge=1, le=200, title="Range in nautical miles")
    simulate: bool = Field(default=False, description="Show a SIM fleet without a receiver.")


class _Vessel(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, str_strip_whitespace=True)
    mmsi: int = Field(strict=True, gt=0, le=999999999)
    name: str | None = Field(default=None, max_length=64)
    last_seen: AwareDatetime
    lat: float = Field(strict=True, ge=-90, le=90)
    lon: float = Field(strict=True, ge=-180, le=180)
    course_deg: float | None = Field(default=None, strict=True, ge=0, lt=360)
    speed_kn: float | None = Field(default=None, strict=True, ge=0, lt=102.3)


class Target(BaseModel):
    name: str
    bearing_deg: float
    distance_nm: float
    speed_kn: float | None
    course_deg: float | None
    last_seen: AwareDatetime

    @property
    def speed(self) -> str:
        return "--" if self.speed_kn is None else f"{self.speed_kn:.1f}"


def _targets(raw: JsonValue, loc: Location, radius: int, now: datetime) -> list[Target] | None:
    rows = raw.get("data") if isinstance(raw, dict) else None
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        return None
    found: dict[int, Target] = {}
    for item in rows:
        try:
            v = _Vessel.model_validate(item)
        except ValidationError:
            continue
        if not timedelta(0) <= now - v.last_seen <= MAX_AGE:
            continue
        previous = found.get(v.mmsi)
        if previous and previous.last_seen >= v.last_seen:
            continue
        coords = loc.latitude, loc.longitude, v.lat, v.lon
        distance = distance_km(*coords) / KM_PER_NM
        if distance <= radius:
            found[v.mmsi] = Target(
                name=v.name or str(v.mmsi),
                distance_nm=distance,
                bearing_deg=bearing_deg(*coords),
                course_deg=v.course_deg,
                speed_kn=v.speed_kn,
                last_seen=v.last_seen,
            )
    return sorted(found.values(), key=lambda t: t.distance_nm)


def _sample(radius: int, now: datetime) -> list[Target]:
    return [
        Target(
            name=name,
            bearing_deg=bearing,
            distance_nm=fraction * radius,
            speed_kn=speed,
            course_deg=course,
            last_seen=now,
        )
        for name, bearing, fraction, speed, course in [
            ("Harbour Star", 57, 0.26, 12.6, 80),
            ("Pilot 7", 177, 0.36, 7.3, 202),
            ("Caspian", 252, 0.49, 0, None),
            ("Kestrel", 320, 0.68, 5.1, 93),
            ("Petrel", 121, 0.81, 14.9, 340),
            ("Reef", 29, 0.89, None, None),
        ]
    ]


class MarineRadarApp(MinutePage[MarineRadarConfig]):
    manifest = AppManifest(
        id="marine_radar",
        name="Marine radar",
        category=AppCategory.TRANSPORT,
        description="Plot recent AIS reports around your location from a local receiver. "
        "For interest only. Never use for navigation.",
        version="1.0.0",
        author="PixelHub",
        profiles=PROFILES,
        min_width=64,
        min_height=32,
        icon_art=("...#...", ".####..", ".#..#..", "#######", ".#####.", ".......", "#.##.##"),
        frame_interval=10,
        refresh_interval=10,
        required_providers=(CUSTOM_HTTP, CUSTOM_FILE, WEBHOOK),
    )
    Config = MarineRadarConfig

    def __init__(self, config: MarineRadarConfig) -> None:
        super().__init__(config)
        self._simulate = config.simulate
        self._sub: DataSubscription[JsonValue] | None = None
        self._targets: list[Target] = []
        self._data = Freshness(DataState.WAITING)
        self._updated: datetime | None = None
        self._notice = ""

    async def start(self, ctx: AppContext) -> None:
        self._simulate = self.config.simulate or ctx.all_simulated
        if not self._simulate and ctx.preferences.location:
            try:
                self._sub = ctx.subscribe_source(
                    CustomSourceRef(source=self.config.source_id), render_on_change=False
                )
            except (LookupError, ValueError, RuntimeError):
                self._sub = None

    async def stop(self) -> None:
        if self._sub:
            self._sub.close()
            self._sub = None
        self._targets = []
        self._updated = None
        self._data = Freshness(DataState.WAITING)

    async def update(self, ctx: UpdateContext) -> None:
        loc = ctx.preferences.location
        snap = self._sub.snapshot if self._sub else None
        self._data = Freshness.of(self._sub, ctx.now)
        self._updated = None
        self._notice = ""
        self._targets = []
        if self._simulate or (snap and snap.simulated):
            self._data = Freshness(DataState.OK, simulated=True)
            self._updated = ctx.now.replace(second=0, microsecond=0)
            self._targets = _sample(self.config.radius_nm, self._updated)
        elif loc is None:
            self._notice = "Set location"
        elif not self._sub:
            self._notice = "Set AIS source"
        elif snap:
            self._updated = snap.fetched_at
            if snap.is_stale(ctx.now) or snap.age(ctx.now) > MAX_AGE:
                self._data = Freshness(DataState.STALE, snap.age(ctx.now))
                self._notice = "AIS expired"
                return
            targets = _targets(snap.value, loc, self.config.radius_nm, ctx.now)
            if targets is None:
                self._notice = "Check AIS data"
                self._data = Freshness(DataState.ERROR)
                self._updated = None
                return
            self._targets = targets
            if not targets:
                self._notice = "No recent fixes"

    def state(self) -> dict[str, Any]:
        return {
            "vessels": [v.model_dump(mode="json") for v in self._targets],
            "radius_nm": self.config.radius_nm,
            "simulated": self._data.simulated,
            "stale": self._data.state is DataState.STALE,
            "notice": self._notice or None,
            "fetched_at": self._updated.isoformat() if self._updated else None,
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        radius = self.config.radius_nm
        detail = "Check Settings" if not self._sub else f"Range {radius} NM"
        if ctx.profile is RenderProfile.MATRIX:
            body = draw_frame(
                canvas,
                ctx,
                title=f"AIS {radius}NM",
                context=f"{len(self._targets)} SEEN" if self._targets else "",
                footer="NOT FOR NAVIGATION"
                if canvas.width >= WIDE_MARGIN_MIN_WIDTH
                else "AIS ONLY",
                data=self._data,
            )
            if self._notice:
                draw_notice(canvas, body, self._notice.upper(), [detail.upper()])
            elif not draw_data_notice(canvas, body, self._data):
                self._led(canvas, body)
            return
        style = style_for(ctx)
        body = draw_page(
            canvas,
            ctx,
            style,
            title="Marine radar",
            context=f"AIS  ·  {radius} NM",
            footer="Not for navigation",
            data=self._data,
            updated=self._updated,
        )
        if self._notice:
            draw_page_notice(canvas, style, body, self._notice, [detail])
        elif not draw_page_data_notice(canvas, style, body, self._data):
            self._page(canvas, style, body)
        apply_burn_in_shift(canvas, ctx)

    def _led(self, canvas: Canvas, body: Rect) -> None:
        chart, text = body.columns([min(body.height, body.width // 2), 0], gap=3)
        plot = Polar.fit(chart, inset=2)
        pen = ImageDraw.Draw(canvas.image)
        for r in (plot.r, plot.r / 2):
            pen.ellipse((plot.cx - r, plot.cy - r, plot.cx + r, plot.cy + r), outline="#244455")
        canvas.pixel(round(plot.cx), round(plot.cy), TEXT)
        first = self._targets[0]
        for t in reversed(self._targets):
            x, y = plot.xy(t.bearing_deg, t.distance_nm / self.config.radius_nm)
            canvas.rect(
                round(x) - 1,
                round(y) - 1,
                3 if t is first else 2,
                3 if t is first else 2,
                CAUTION if t is first else GOOD,
                filled=True,
            )
        labels = [
            first.name.upper(),
            f"{first.distance_nm:.1f}NM {compass_point(first.bearing_deg)}",
            f"{first.speed} KT",
        ]
        for i, (row, label) in enumerate(zip(text.rows(3), labels, strict=True)):
            font = load_font(
                "6x10" if i == 0 and row.height >= load_font("6x10").line_height else "4x6"
            )
            canvas.text(
                row.x,
                row.y + (row.height - font.line_height) // 2,
                fit_text(label, font, row.width),
                font,
                (CAUTION, TEXT, LABEL)[i],
            )

    def _page(self, canvas: Canvas, style: Style, body: Rect) -> None:
        m = Metrics.of(canvas.width, canvas.height)
        edge = min(body.width, body.height, int(max(body.width, body.height) * 0.55))
        chart, listing = stack(body, [edge, 1.0], gap=m.gap, vertical=body.height > body.width)
        plot = Polar.fit(chart, inset=max(10, edge // 14))
        polar_grid(canvas, style, plot, [(0.5, ""), (1.0, "")])
        with Pen(canvas, style, chart) as pen:
            pen.circle(plot.cx, plot.cy, 3, fill=style.text)
            for t in reversed(self._targets):
                x, y = plot.xy(t.bearing_deg, t.distance_nm / self.config.radius_nm)
                first = t is self._targets[0]
                ink = style.caution if first else style.good
                if t.course_deg is not None:
                    pen.line([(x, y), polar(x, y, max(9, plot.r * 0.12), t.course_deg)], ink, 2)
                pen.circle(x, y, 4, fill=ink)
                if first:
                    pen.circle(x, y, 8, outline=ink, width=2)
        columns = [
            HCol(2.2, title="Vessel"),
            HCol(1.0, Align.RIGHT, "NM"),
            HCol(0.8, Align.RIGHT, "Dir"),
            HCol(1.0, Align.RIGHT, "kt"),
        ]
        rows: list[list[str | HCell]] = [
            [
                HCell(t.name, "caution" if i == 0 else "strong"),
                f"{t.distance_nm:.1f}",
                compass_point(t.bearing_deg),
                t.speed,
            ]
            for i, t in enumerate(self._targets)
        ]
        size = max(
            m.label_for(style), min(listing.width // 16, round(m.em * 1.3), listing.height // 12)
        )
        table(canvas, style, listing, columns, rows, size=size)
