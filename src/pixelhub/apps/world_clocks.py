"""World clocks: two to six cities as a table of local times.

Each row has a day/night dot (from the local hour), the city, a ``+1``/``-1`` marker
when its date differs from home, and the time. The home city is highlighted; with
more cities than fit, the table pages.
"""

from __future__ import annotations

import zoneinfo
from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from pixelhub.apps.native import PROFILES, MinutePage, paper_time
from pixelhub.render.color import AMBER
from pixelhub.sdk import (
    RGB,
    Align,
    AppCategory,
    AppManifest,
    BitmapFont,
    Canvas,
    Cell,
    ColorValue,
    Column,
    Preferences,
    Rect,
    RenderContext,
    RenderProfile,
    TimeZoneName,
    UpdateContext,
    draw_frame,
    load_font,
)
from pixelhub.sdk.hires import Metrics, cap, draw_fitted, style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page
from pixelhub.sdk.panels import big_number, panel, stack
from pixelhub.sdk.screen import LABEL, TEXT
from pixelhub.sdk.widgets import draw_page_dots, draw_table, page_index

MAX_CITIES = 6
DAY: RGB = (255, 200, 60)
TWILIGHT: RGB = (200, 100, 40)
NIGHT: RGB = (60, 80, 170)
DOT = "•"
WIDE = 96


class WorldClocksConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city_1: str = Field(default="", max_length=14, description="Label; empty: the zone's city name")
    zone_1: TimeZoneName | None = Field(
        default="Europe/London", description="IANA time zone; empty: row not used"
    )
    city_2: str = Field(default="", max_length=14, description="Label; empty: the zone's city name")
    zone_2: TimeZoneName | None = Field(
        default="America/New_York", description="IANA time zone; empty: row not used"
    )
    city_3: str = Field(default="", max_length=14, description="Label; empty: the zone's city name")
    zone_3: TimeZoneName | None = Field(
        default="Asia/Tokyo", description="IANA time zone; empty: row not used"
    )
    city_4: str = Field(default="", max_length=14, description="Label; empty: the zone's city name")
    zone_4: TimeZoneName | None = Field(
        default="Australia/Sydney", description="IANA time zone; empty: row not used"
    )
    city_5: str = Field(default="", max_length=14, description="Label; empty: the zone's city name")
    zone_5: TimeZoneName | None = Field(
        default=None, description="IANA time zone; empty: row not used"
    )
    city_6: str = Field(default="", max_length=14, description="Label; empty: the zone's city name")
    zone_6: TimeZoneName | None = Field(
        default=None, description="IANA time zone; empty: row not used"
    )
    home: int = Field(
        default=0,
        ge=0,
        le=MAX_CITIES,
        description="Row number of the home city (1-6); 0: the row in the system time zone",
    )
    hour_format: Literal[12, 24] | None = Field(
        default=None, description="12 or 24. Empty follows the system setting."
    )
    page_seconds: int = Field(default=8, ge=2, le=120, description="Seconds per page")
    home_color: ColorValue = AMBER

    @field_validator(*(f"zone_{n}" for n in range(1, MAX_CITIES + 1)), mode="before")
    @classmethod
    def _empty_is_unset(cls, value: object) -> object:
        return None if value == "" else value

    @model_validator(mode="after")
    def _two_cities(self) -> WorldClocksConfig:
        if len(self.cities()) < 2:  # noqa: PLR2004
            raise ValueError("set at least two time zones")
        return self

    def cities(self) -> list[tuple[str, str]]:
        """(label, zone) of each used row, in order."""
        rows: list[tuple[str, str]] = []
        for n in range(1, MAX_CITIES + 1):
            zone: str | None = getattr(self, f"zone_{n}")
            if zone:
                label: str = getattr(self, f"city_{n}").strip()
                rows.append((label or zone.rsplit("/", 1)[-1].replace("_", " "), zone))
        return rows


@dataclass(frozen=True, slots=True)
class CityTime:
    label: str
    zone: str
    local: datetime
    day_offset: int
    """Calendar days ahead of (or behind) home."""
    home: bool


def zone_key(zone: tzinfo | None) -> str | None:
    return getattr(zone, "key", None)


def sky_color(hour: int) -> RGB:
    """Day/night dot: day 07-19, twilight the hour either side, else night."""
    if 7 <= hour < 19:  # noqa: PLR2004
        return DAY
    if hour in {6, 19}:
        return TWILIGHT
    return NIGHT


def city_times(
    config: WorldClocksConfig, now: datetime, preferences: Preferences
) -> list[CityTime]:
    cities = config.cities()
    home = config.home - 1
    if not 0 <= home < len(cities):
        system = zone_key(preferences.timezone) or zone_key(preferences.localize(now).tzinfo)
        home = next((i for i, (_, z) in enumerate(cities) if z == system), -1)
    home_date: date = (
        now.astimezone(zoneinfo.ZoneInfo(cities[home][1]))
        if home >= 0
        else preferences.localize(now)
    ).date()
    out: list[CityTime] = []
    for i, (label, zone) in enumerate(cities):
        local = now.astimezone(zoneinfo.ZoneInfo(zone))
        out.append(CityTime(label.upper(), zone, local, (local.date() - home_date).days, i == home))
    return out


def format_time(local: datetime, hour_format: int) -> str:
    if hour_format == 24:  # noqa: PLR2004
        return f"{local:%H:%M}"
    return f"{local.hour % 12 or 12}:{local:%M}{'A' if local.hour < 12 else 'P'}"  # noqa: PLR2004


class WorldClocksApp(MinutePage[WorldClocksConfig]):
    manifest = AppManifest(
        profiles=PROFILES,
        id="world_clocks",
        name="World clocks",
        description="Local time in two to six cities, with day/night and date markers.",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.UTILITIES,
        icon_art=("..###..", ".#.#.#.", "#..#..#", "####..#", "#.....#", ".#...#.", "..###.."),
        min_width=64,
        min_height=32,
        refresh_interval=30.0,
        frame_interval=1.0,
    )
    Config = WorldClocksConfig

    def __init__(self, config: WorldClocksConfig) -> None:
        super().__init__(config)
        self._state: dict[str, Any] = {}

    async def update(self, ctx: UpdateContext) -> None:
        self._state = {
            "cities": [
                {
                    "label": c.label,
                    "zone": c.zone,
                    "local": c.local.isoformat(timespec="seconds"),
                    "day_offset": c.day_offset,
                    "home": c.home,
                }
                for c in city_times(self.config, ctx.now, ctx.preferences)
            ]
        }

    def state(self) -> dict[str, Any]:
        return dict(self._state)

    def _native(self, canvas: Canvas, ctx: RenderContext) -> None:
        cities = city_times(self.config, ctx.now, ctx.preferences)
        home = next((city for city in cities if city.home), None)
        ref = home.local if home else ctx.preferences.localize(ctx.now)
        style = style_for(ctx)
        m = Metrics.of(canvas.width, canvas.height)
        body = draw_page(
            canvas,
            ctx,
            style,
            title="World clocks",
            context=f"{ref:%a %d %b}",
            footer=f"Home · {home.label}" if home else "Local dates",
        )
        # Each row has the same two anchors, regardless of label length or UTC offset.
        for i, (city, row) in enumerate(
            zip(cities, stack(body, [1.0] * len(cities), gap=m.gap), strict=True)
        ):
            if i and style.eink:
                canvas.hline(body.x, row.y - m.gap // 2, body.width, style.border)
            inner = panel(canvas, style, row)
            name, time = stack(inner, [1.0, 1.0], gap=m.gap, vertical=False)
            hour_format = self.config.hour_format or ctx.preferences.hour_format
            clock = format_time(city.local, hour_format)
            ink = style.signal(self.config.home_color) if city.home else style.text
            big_number(canvas, style, time, clock, max_size=m.em * 4, color=ink, align=Align.RIGHT)
            label = city.label
            if city.day_offset:
                label += f"  {city.day_offset:+d}"
            size = min(m.em * 2, max(m.label_for(style), name.height // 2))
            show_date = name.height >= 2 * m.em
            baseline = name.y + (name.height + cap(size) - (m.em if show_date else 0)) // 2
            draw_fitted(
                canvas,
                style,
                name.x,
                baseline,
                label,
                width=name.width,
                size=size,
                weight="semibold",
                color=ink,
            )
            if show_date:
                draw_fitted(
                    canvas,
                    style,
                    name.x,
                    baseline + m.em,
                    f"{city.local:%a %d %b · %Z}",
                    width=name.width,
                    size=m.label_for(style),
                    color=style.muted,
                )

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is not RenderProfile.MATRIX:
            self._native(canvas, paper_time(ctx))
            apply_burn_in_shift(canvas, ctx)
            return
        cities = city_times(self.config, ctx.now, ctx.preferences)
        hour_format = self.config.hour_format or ctx.preferences.hour_format
        home = next((c for c in cities if c.home), None)
        reference = home.local if home else ctx.preferences.localize(ctx.now)
        wide = canvas.width >= WIDE
        footer = f"HOME {home.label}  {home.local:%Z}" if home else "HOME NOT IN LIST"
        body = draw_frame(
            canvas,
            ctx,
            title="WORLD CLOCKS" if wide else "WORLD",
            context=f"{reference:%a %d %b}".upper() if wide else f"{reference:%a %d}".upper(),
            footer=footer,
        )
        rows = [self._row(c, hour_format, compact=not wide) for c in cities]
        style = _style(rows, body.width, body.height)
        page = page_index(ctx.now, self.config.page_seconds, style.pages)
        shown = rows[page * style.per_page : (page + 1) * style.per_page]
        draw_table(
            canvas,
            Rect(body.x, body.y, body.width - (3 if style.pages > 1 else 0), body.height),
            style.columns,
            shown,
            font=style.font,
            row_height=style.row_height,
            gap=style.gap,
        )
        if style.pages > 1:
            draw_page_dots(canvas, body.right - 1, body.y, style.pages, page)

    def _row(self, city: CityTime, hour_format: int, *, compact: bool) -> list[Cell]:
        ink = self.config.home_color if city.home else TEXT
        offset = f"{city.day_offset:+d}" if city.day_offset else ""
        # On the small matrix the day marker takes the place of the dot.
        # Its colour still carries the local time of day.
        marker = offset if compact and offset else DOT
        return [
            Cell(marker, sky_color(city.local.hour)),
            Cell(city.label, ink),
            *([] if compact else [Cell(offset, LABEL)]),
            Cell(format_time(city.local, hour_format), ink),
        ]


@dataclass(frozen=True, slots=True)
class _Style:
    font: BitmapFont
    row_height: int
    gap: int
    columns: list[Column]
    pages: int
    per_page: int


STYLES = (("7x13B", 15, 3), ("6x10", 11, 2), ("5x8", 9, 2), ("4x6", 8, 1))
"""(font, row height, column gap), largest first."""


def _style(rows: list[list[Cell]], width: int, height: int) -> _Style:
    """Fewest pages, then the largest font whose labels fit unclipped.

    One extra page is allowed to avoid clipping; failing that, labels are clipped (to
    no fewer than four letters unless even the smallest font needs it).
    """
    count = len(rows)
    column_count = len(rows[0])
    fewest = -(-count // max(1, height // STYLES[-1][1]))
    for strict in (True, False):
        for pages in range(fewest, fewest + 2 if strict else fewest + 1):
            per_page = -(-count // pages)
            for name, row_height, gap in STYLES:
                if per_page * row_height > height:
                    continue
                font = load_font(name)
                widths = [
                    max(font.text_width(r[i].text or "") for r in rows) for i in range(column_count)
                ]
                widths[0] += 1
                # Separate "+1" from "08:47" by a visible character space. Without
                # this gutter the offset reads like part of a three-digit hour.
                if column_count == 4 and widths[2]:  # noqa: PLR2004
                    widths[3] += max(0, font.text_width(" ") - gap)
                usable = width - (3 if pages > 1 else 0)
                spare = usable - widths[0] - sum(widths[2:]) - gap * (column_count - 1)
                clipped = widths[1] > spare
                readable = spare >= font.text_width("MMMM") or name == STYLES[-1][0]
                if clipped and (strict or not readable):
                    continue
                columns = [Column(widths[0]), Column(0)] + [
                    Column(max(1, w), Align.RIGHT) for w in widths[2:]
                ]
                return _Style(font, row_height, gap, columns, pages, per_page)
    raise AssertionError("unreachable: the smallest style always fits one row")
