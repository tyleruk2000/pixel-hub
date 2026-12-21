"""Sun & moon: today's sun times with an elevation arc, and the moon's phase.

Everything is computed locally (see ``astronomy``) from the location set under
Settings. Two pages rotate: the sun (rise, set, civil twilight, solar noon, day
length, and an arc of the sun's elevation across the day with the sun on it) and the
moon (a pixel picture of the lit disc, the phase name, the lit percentage and the next
new and full moons). Polar day and night are shown as such.
"""

from __future__ import annotations

import dataclasses
import math
from datetime import date, datetime, timedelta
from functools import cache
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from pixelhub.apps import sun_moon_hires as hires
from pixelhub.apps.astronomy import MoonNow, SunDay, moon_now, solar_elevation, sun_day
from pixelhub.render.color import scale
from pixelhub.sdk import (
    RGB,
    AppCategory,
    AppManifest,
    AppPlugin,
    Canvas,
    Location,
    Preferences,
    Rect,
    RenderContext,
    RenderProfile,
    UpdateContext,
    draw_frame,
    draw_notice,
    frame_layout,
    load_font,
)
from pixelhub.sdk.hires import style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page, draw_page_notice
from pixelhub.sdk.screen import ACCENT, CAUTION, FAINT, LABEL, TEXT
from pixelhub.sdk.widgets import page_index

SUN: RGB = (255, 196, 40)
DUSK: RGB = (230, 110, 40)
NIGHT: RGB = (60, 80, 170)
MOON_LIT: RGB = (236, 230, 196)
MOON_DARK: RGB = (34, 34, 46)
ARC_BELOW = 18.0
"""Degrees below the horizon the arc shows (astronomical twilight)."""
WIDE = 96


class SunMoonConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pages: Literal["both", "sun", "moon"] = Field(default="both", description="What to show")
    page_seconds: int = Field(default=10, ge=3, le=600, description="Seconds per page")
    hour_format: Literal[12, 24] | None = Field(
        default=None, description="12 or 24. Empty follows the system setting."
    )


def sky_color(elevation: float) -> RGB:
    if elevation > 0:
        return SUN
    if elevation > -6:  # noqa: PLR2004 - civil twilight
        return DUSK
    return NIGHT


@cache
def elevation_curve(
    day: date, latitude: float, longitude: float, zone_key: str, columns: int
) -> tuple[float, ...]:
    """Elevation at the middle of each of ``columns`` slices of the local day."""
    zone = ZoneInfo(zone_key)
    start = datetime.combine(day, datetime.min.time(), tzinfo=zone)
    step = timedelta(days=1) / columns
    return tuple(
        solar_elevation(start + step * (i + 0.5), latitude, longitude) for i in range(columns)
    )


class SunMoonApp(AppPlugin[SunMoonConfig]):
    manifest = AppManifest(
        id="sun_moon",
        name="Sun & moon",
        description="Sunrise, sunset, twilight, day length and the sun's path today; the "
        "moon's phase. Computed locally from your location.",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.UTILITIES,
        icon_art=("...#...", ".#...#.", "..###..", "#.###.#", "..###..", ".#...#.", "...#..."),
        min_width=64,
        min_height=32,
        refresh_interval=60.0,
        frame_interval=10.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd", "amoled"),
    )
    Config = SunMoonConfig

    def __init__(self, config: SunMoonConfig) -> None:
        super().__init__(config)
        self._state: dict[str, Any] = {}

    async def update(self, ctx: UpdateContext) -> None:
        moon = moon_now(ctx.now)
        state: dict[str, Any] = {
            "moon": {
                "phase": moon.name,
                "illumination": round(moon.illumination, 3),
                "age_days": round(moon.age_days, 1),
                "next_new": moon.next_new.isoformat(timespec="minutes"),
                "next_full": moon.next_full.isoformat(timespec="minutes"),
            },
            "sun": None,
        }
        loc = ctx.preferences.location
        if loc is not None:
            day = sun_day(ctx.preferences.localize(ctx.now).date(), loc.latitude, loc.longitude)

            def iso(at: datetime | None) -> str | None:
                return at.isoformat(timespec="seconds") if at else None

            state["sun"] = {
                "sunrise": iso(day.sunrise),
                "sunset": iso(day.sunset),
                "civil_dawn": iso(day.dawn),
                "civil_dusk": iso(day.dusk),
                "solar_noon": iso(day.noon),
                "day_length_s": round(day.length.total_seconds()),
                "polar": day.polar,
                "elevation": round(solar_elevation(ctx.now, loc.latitude, loc.longitude), 1),
            }
        self._state = state

    def state(self) -> dict[str, Any]:
        return dict(self._state)

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is not RenderProfile.MATRIX:
            self._render_hires(canvas, ctx)
            apply_burn_in_shift(canvas, ctx)
            return
        pages = ["sun", "moon"] if self.config.pages == "both" else [self.config.pages]
        page = pages[page_index(ctx.now, self.config.page_seconds, len(pages))]
        if page == "moon":
            self._moon(canvas, ctx)
            return
        loc = ctx.preferences.location
        if loc is None:
            body = draw_frame(canvas, ctx, title="SUN", rule=CAUTION)
            draw_notice(canvas, body, "SET LOCATION", ["IN THE WEB UI", "UNDER SETTINGS"])
            return
        self._sun(canvas, ctx, loc)

    def _render_hires(self, canvas: Canvas, ctx: RenderContext) -> None:
        """Sun and moon on one page (``sun_moon_hires``)."""
        style = style_for(ctx)
        paper = ctx.profile is RenderProfile.EINK
        at = hires.paper_time(ctx.now) if paper else ctx.now
        loc = ctx.preferences.location
        prefs = ctx.preferences
        if self.config.hour_format is not None:
            prefs = dataclasses.replace(prefs, hour_format=self.config.hour_format)
        hctx = dataclasses.replace(ctx, preferences=prefs)
        body = draw_page(
            canvas,
            hctx,
            style,
            title="Sun & moon",
            context=f"{loc.name} · {prefs.localize(at):%a %d %b}" if loc else "",
            footer="Computed on this server",
            updated=at,
        )
        if loc is None:
            draw_page_notice(canvas, style, body, "Set your location", ["Settings, in the web UI"])
            return
        day = sun_day(prefs.localize(at).date(), loc.latitude, loc.longitude)
        hires.draw(canvas, style, body, hires.SkyToday(hctx, loc, day, moon_now(at), at))

    def next_change(self, ctx: RenderContext) -> datetime | None:
        """Paper: the next 10-minute step of the sun marker."""
        return hires.next_step(ctx.now) if ctx.profile is RenderProfile.EINK else None

    def _hhmm(self, at: datetime | None, preferences: Preferences) -> str | None:
        if at is None:
            return None
        local = preferences.localize(at)
        if (self.config.hour_format or preferences.hour_format) == 24:  # noqa: PLR2004
            return f"{local:%H:%M}"
        return f"{local.hour % 12 or 12}:{local:%M}{'A' if local.hour < 12 else 'P'}"  # noqa: PLR2004

    # -- sun -------------------------------------------------------------------------------

    def _sun(self, canvas: Canvas, ctx: RenderContext, loc: Location) -> None:
        prefs = ctx.preferences
        local = prefs.localize(ctx.now)
        day = sun_day(local.date(), loc.latitude, loc.longitude)
        elevation = solar_elevation(ctx.now, loc.latitude, loc.longitude)
        compact = frame_layout(canvas.width, canvas.height).compact
        body = draw_frame(
            canvas,
            ctx,
            title="SUN",
            context=loc.name.upper(),
            rule=sky_color(elevation),
            footer=self._sun_footer(day, elevation, ctx.now, loc),
        )
        arc_height = 12 if compact else 20
        arc = Rect(body.x, body.y, body.width, arc_height)
        self._draw_arc(canvas, arc, local, loc)
        rows = Rect(body.x, arc.bottom + (1 if compact else 2), body.width, 0)
        hhmm = self._hhmm
        if compact:
            if day.polar is not None:
                polar = "UP ALL DAY" if day.polar == "day" else "NO SUNRISE"
                canvas.text(rows.x, rows.y, polar, load_font("4x6"), LABEL)
            else:
                self._pair_row(
                    canvas,
                    rows,
                    ("\u2191", hhmm(day.sunrise, prefs)),
                    ("\u2193", hhmm(day.sunset, prefs)),
                    tiny=True,
                )
            return
        hours, rest = divmod(round(day.length.total_seconds() / 60), 60)
        lines = (
            (("RISE", hhmm(day.sunrise, prefs)), ("SET", hhmm(day.sunset, prefs))),
            (("DAWN", hhmm(day.dawn, prefs)), ("DUSK", hhmm(day.dusk, prefs))),
            (("NOON", hhmm(day.noon, prefs)), ("DAY", f"{hours}H{rest:02d}")),
        )
        for i, (left, right) in enumerate(lines):
            self._pair_row(canvas, Rect(rows.x, rows.y + i * 8, rows.width, 8), left, right)

    @staticmethod
    def _pair_row(
        canvas: Canvas,
        rect: Rect,
        left: tuple[str, str | None],
        right: tuple[str, str | None],
        *,
        tiny: bool = False,
    ) -> None:
        """Two label/value pairs, the second starting at the middle of ``rect``."""
        label_font = load_font("4x6")
        value_font = load_font("4x6" if tiny else "5x8")
        half = rect.width // 2
        for i, (label, value) in enumerate((left, right)):
            x = rect.x + i * (half + (2 if not tiny else 0))
            baseline = rect.y + value_font.ascent
            canvas.text(x, baseline - label_font.ascent, label, label_font, LABEL)
            vx = x + label_font.text_width(label) + (2 if tiny else 3)
            if tiny:
                vx = x + label_font.text_width(label) + 1
            canvas.text(vx, rect.y, value or "--", value_font, TEXT if value else FAINT)

    def _draw_arc(self, canvas: Canvas, rect: Rect, local: datetime, loc: Location) -> None:
        """The sun's elevation across the local day: above the horizon in warm tones."""
        zone = getattr(local.tzinfo, "key", "UTC")
        curve = elevation_curve(local.date(), loc.latitude, loc.longitude, zone, rect.width)
        high = max(10.0, *curve)
        below = max(2, rect.height // 5)
        horizon = rect.bottom - 1 - below
        above = horizon - rect.y

        def y_of(elevation: float) -> int:
            if elevation >= 0:
                return horizon - round(elevation / high * above)
            return horizon + round(min(1.0, -elevation / ARC_BELOW) * below)

        canvas.hline(rect.x, horizon, rect.width, FAINT)
        for hour in (6, 12, 18):
            canvas.pixel(rect.x + rect.width * hour // 24, horizon + 1, LABEL)
        for i, elevation in enumerate(curve):
            if elevation >= 0:
                color = scale(SUN, 0.45)
            elif elevation > -6:  # noqa: PLR2004
                color = scale(DUSK, 0.4)
            else:
                color = scale(NIGHT, 0.5)
            if i % 2 == 0 or elevation >= 0:
                canvas.pixel(rect.x + i, y_of(elevation), color)
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
        fraction = (local - midnight).total_seconds() / 86400
        column = min(rect.width - 1, int(fraction * rect.width))
        cx, cy = rect.x + column, y_of(curve[column])
        color = sky_color(curve[column])
        canvas.rect(cx - 1, cy - 1, 3, 3, color, filled=True)
        if curve[column] > 0:
            for dx, dy in ((0, -2), (0, 2), (-2, 0), (2, 0)):
                canvas.pixel(cx + dx, cy + dy, scale(SUN, 0.6))

    def _sun_footer(self, day: SunDay, elevation: float, now: datetime, loc: Location) -> str:
        where = f"SUN {elevation:+.0f}°"
        if day.polar == "day":
            return f"{where}  POLAR DAY"
        if day.polar == "night":
            return f"{where}  POLAR NIGHT"
        tomorrow = sun_day(day.noon.date() + timedelta(days=1), loc.latitude, loc.longitude)
        events = (("RISES", day.sunrise), ("SETS", day.sunset), ("RISES", tomorrow.sunrise))
        nxt = next(((verb, at) for verb, at in events if at and at > now), None)
        if nxt is None:
            return where
        minutes = int((nxt[1] - now).total_seconds() // 60)
        return f"{where}  {nxt[0]} IN {minutes // 60}H{minutes % 60:02d}"

    # -- moon ------------------------------------------------------------------------------

    def _moon(self, canvas: Canvas, ctx: RenderContext) -> None:
        moon = moon_now(ctx.now)
        loc = ctx.preferences.location
        south = loc is not None and loc.latitude < 0
        compact = frame_layout(canvas.width, canvas.height).compact
        prefs = ctx.preferences
        new, full = prefs.localize(moon.next_new), prefs.localize(moon.next_full)
        footer = f"FULL {full:%a %d %b}  NEW {new:%a %d %b}".upper()
        if full > new:
            footer = f"NEW {new:%a %d %b}  FULL {full:%a %d %b}".upper()
        body = draw_frame(
            canvas,
            ctx,
            title="MOON",
            context=f"{moon.illumination * 100:.0f}% LIT"
            if compact
            else f"{prefs.localize(ctx.now):%a %d %b}".upper(),
            rule=ACCENT,
            footer=footer,
        )
        radius = min(body.height // 2 - (2 if compact else 1), 17)
        cx = body.x + radius + (2 if not compact else 1)
        cy = body.y + body.height // 2
        draw_moon(canvas, cx, cy, radius, moon, mirror=south)
        x = cx + radius + (6 if not compact else 4)
        words = moon.name.split(" ", 1)
        name_font = load_font("6x10" if not compact else "4x6")
        line = name_font.line_height + (0 if compact else 1)
        y = body.y + (1 if compact else 3)
        for word in words:
            canvas.text(x, y, word, name_font, TEXT)
            y += line
        if compact:
            return
        label, value = load_font("4x6"), load_font("5x8")
        y += 3
        rows = (("LIT", f"{moon.illumination * 100:.0f}%"), ("AGE", f"{moon.age_days:.1f} D"))
        for label_text, text in rows:
            canvas.text(x, y + value.ascent - label.ascent, label_text, label, LABEL)
            canvas.text(x + 17, y, text, value, TEXT)
            y += 9


def draw_moon(
    canvas: Canvas, cx: int, cy: int, radius: int, moon: MoonNow, *, mirror: bool
) -> None:
    """The disc with its lit part, as seen from the northern hemisphere unless ``mirror``.

    Waxing, the lit side is to the right of a terminator at ``x = cos(E)·√(1-y²)``;
    waning, to the left of ``x = -cos(E)·√(1-y²)``. The dark side is drawn faintly.
    """
    c = math.cos(math.radians(moon.elongation))
    r = radius + 0.5
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if dx * dx + dy * dy > r * r:
                continue
            x, y = (dx + 0.5 * (dx > 0) - 0.5 * (dx < 0)) / r, dy / r
            edge = c * math.sqrt(max(0.0, 1.0 - y * y))
            side = -x if mirror else x
            lit = side > edge if moon.waxing else side < -edge
            canvas.pixel(cx + dx, cy + dy, MOON_LIT if lit else MOON_DARK)
