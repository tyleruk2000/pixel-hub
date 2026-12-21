"""Satellite passes: where the ISS is now, when your satellites next rise, and a table
of upcoming passes, from CelesTrak elements propagated locally with SGP4.

Works offline from the last elements it has (positions stay good for days; the
footer shows their age), also after a restart: the last live elements are kept in the
app's storage and shown as stale, with their age, until CelesTrak answers again.
Passes need the location from Settings; the map does not.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, field_validator

from pixelhub.apps import satellites_hires as hires
from pixelhub.apps.orbit import Observer
from pixelhub.apps.passes import Pass, position_at
from pixelhub.apps.satellite_catalog import CATALOG, Satellite, SatelliteKey, custom
from pixelhub.apps.satellite_forecast import Forecast, compute, elements_key
from pixelhub.apps.satellite_screens import (
    VISIBLE,
    clock,
    countdown,
    draw_dome,
    draw_map,
    tle_age,
)
from pixelhub.providers.celestrak import (
    ATTRIBUTION,
    ATTRIBUTION_URL,
    MAX_SATELLITES,
    CelestrakElements,
    Elements,
    ElementSet,
)
from pixelhub.providers.geo import compass_point
from pixelhub.sdk import (
    RGB,
    Align,
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    Cell,
    Column,
    DataState,
    DataSubscription,
    Freshness,
    RenderContext,
    RenderProfile,
    StorageError,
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
    next_minute,
)
from pixelhub.sdk.screen import ACCENT, CAUTION, GOOD, LABEL, TEXT, fit_text
from pixelhub.sdk.widgets import MISSING, draw_table, page_index

OLD_ELEMENTS = timedelta(days=3)
"""Elements older than this are flagged (LEO predictions drift by minutes after a week)."""
TABLE_ROWS = 5
MAX_NORAD_ID = 999_999_999
TABLE_PAGES = 2

PageKind = Literal["map", "next", "table", "noloc"]


def _all_default() -> list[SatelliteKey]:
    return ["iss"]


class SatelliteConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    satellites: list[SatelliteKey] = Field(
        default_factory=_all_default,
        description="Satellites to track; the first is drawn on the map. Stations: iss, css. "
        "Weather (137 MHz LRPT, 1.7 GHz AHRPT): meteor-m2-3, meteor-m2-4, metop-b, metop-c. "
        "Amateur radio: so-50, ao-91, po-101, ao-27, rs-44, fo-29, ao-7, ao-73, sonate-2, "
        "tevel2-1. Science: hst. Each one is one CelesTrak request per refresh.",
        json_schema_extra={"uniqueItems": True},
    )
    custom_norad_ids: list[str] = Field(
        default_factory=list,
        max_length=4,
        description="More satellites by NORAD catalogue number, e.g. 25338.",
    )
    min_elevation: int = Field(
        default=10, ge=0, le=60, description="Ignore passes lower than this (degrees)."
    )
    visible_only: bool = Field(
        default=False,
        description="Only passes you can see with the eye (sunlit satellite, dark sky).",
    )
    show_map: bool = Field(default=True, description="The world map with the ground track.")
    show_table: bool = Field(default=True, description="A table of upcoming passes.")
    page_seconds: int = Field(default=10, ge=3, le=120, description="Seconds per page.")
    notify: bool = Field(
        default=False,
        description="Raise a satellite.pass event (see Automation) before each pass.",
    )
    notify_minutes: int = Field(
        default=5, ge=1, le=60, description="How many minutes before the pass starts."
    )

    @field_validator("satellites")
    @classmethod
    def _ordered(cls, value: list[SatelliteKey]) -> list[SatelliteKey]:
        return list(dict.fromkeys(value))

    @field_validator("custom_norad_ids", mode="before")
    @classmethod
    def _ids(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.replace(",", " ").split()
        if isinstance(value, list):
            ids = [str(v).strip() for v in value if str(v).strip()]
            bad = [v for v in ids if not v.isdigit() or not 0 < int(v) <= MAX_NORAD_ID]
            if bad:
                raise ValueError(f"not catalogue numbers: {', '.join(bad)}")
            return list(dict.fromkeys(str(int(v)) for v in ids))
        return value

    def tracked(self) -> list[Satellite]:
        chosen = [CATALOG[k] for k in self.satellites]
        known = {s.norad_id for s in chosen}
        extra = [custom(int(i)) for i in self.custom_norad_ids if int(i) not in known]
        return [*chosen, *extra][:MAX_SATELLITES]


@dataclass(frozen=True, slots=True)
class _Page:
    kind: PageKind
    satellite: Satellite | None = None
    sub: int = 0


def _short(satellite: Satellite, elements: Elements | None) -> str:
    if satellite.group is None and elements is not None:  # added by catalogue number
        return elements.name.split("(")[0].strip()[:8].upper()
    return satellite.short


def _pass_json(p: Pass, name: str) -> dict[str, Any]:
    return {
        "norad_id": p.norad_id,
        "satellite": name,
        "rise": p.rise.isoformat(),
        "rise_azimuth": round(p.rise_azimuth, 1),
        "peak": p.peak.isoformat(),
        "max_elevation": round(p.max_elevation, 1),
        "set": p.set.isoformat(),
        "set_azimuth": round(p.set_azimuth, 1),
        "visible": p.visible,
        "track": [
            {
                "at": t.at.isoformat(),
                "azimuth": round(t.azimuth, 1),
                "elevation": round(t.elevation, 1),
            }
            for t in p.track
        ],
    }


SAVED_KEY = "elements"
log = logging.getLogger(__name__)


def _load_saved(raw: object) -> tuple[ElementSet, datetime] | None:
    """Elements saved by an earlier run, or None if absent or unreadable."""
    if not isinstance(raw, dict):
        return None
    try:
        fetched_at = datetime.fromisoformat(str(raw["fetched_at"]))
        return ElementSet.model_validate(raw["elements"]), fetched_at
    except (KeyError, ValueError, ValidationError):
        return None


class SatellitesApp(AppPlugin[SatelliteConfig]):
    manifest = AppManifest(
        id="satellites",
        name="Satellite passes",
        description="Where the ISS is now and when the ISS and amateur radio satellites next "
        "pass over you, with visible passes marked.",
        icon="satellite",
        icon_art=(
            "#.....#",
            "##...##",
            ".##.##.",
            "...#...",
            ".##.##.",
            "##...##",
            "#.....#",
        ),
        category=AppCategory.RADIO_SPACE,
        version="1.0.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        frame_interval=1.0,
        # Check for the first elements during short rotations. CelesTrak polling
        # and the expensive forecast recomputation have their own slower cadence.
        refresh_interval=1.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd"),
        required_providers=(CelestrakElements.id,),
        attribution=ATTRIBUTION,
        attribution_url=ATTRIBUTION_URL,
    )
    Config = SatelliteConfig

    def __init__(self, config: SatelliteConfig) -> None:
        super().__init__(config)
        self._ctx: AppContext | None = None
        self._sub: DataSubscription[ElementSet] | None = None
        self._saved: tuple[ElementSet, datetime] | None = None
        """Elements kept from an earlier run, with when they were fetched."""
        self._observer: Observer | None = None
        self._tracked = config.tracked()
        self._forecast: Forecast | None = None
        self._simulated = False
        self._announced: set[str] = set()

    async def start(self, ctx: AppContext) -> None:
        self._ctx = ctx
        simulated = ctx.is_simulated(CelestrakElements.id)
        self._saved = None if simulated else _load_saved(ctx.storage.get(SAVED_KEY))
        location = ctx.preferences.location
        observer = Observer(location.latitude, location.longitude) if location else None
        if observer != self._observer or simulated != self._simulated:
            self._forecast = None
            self._observer = observer
            self._simulated = simulated
        if self._tracked:
            ids = [s.norad_id for s in self._tracked]
            self._sub = ctx.subscribe(CelestrakElements(ids))

    async def stop(self) -> None:
        if self._sub is not None:
            self._sub.close()
            self._sub = None
        self._ctx = None

    # -- data --------------------------------------------------------------------------

    def _element_set(self) -> tuple[ElementSet, datetime] | None:
        """The live elements with when they were fetched, else those saved earlier."""
        snapshot = self._sub.snapshot if self._sub is not None else None
        if snapshot is not None:
            return snapshot.value, snapshot.fetched_at
        return self._saved

    def _elements(self) -> list[Elements]:
        current = self._element_set()
        if current is None:
            return []
        found = [current[0].get(s.norad_id) for s in self._tracked]
        return [e for e in found if e is not None]

    def _freshness(self, now: datetime) -> Freshness:
        """Saved elements count as stale data of their real age (they may be days old)."""
        data = Freshness.of(self._sub, now)
        if data.has_data or self._saved is None:
            return data
        return Freshness(DataState.STALE, now - self._saved[1], error=data.error)

    def _save(self) -> None:
        """Keep live elements for the next start (once per fetch: every few hours)."""
        snapshot = self._sub.snapshot if self._sub is not None else None
        if snapshot is None or snapshot.simulated or self._ctx is None:
            return
        if self._saved is not None and self._saved[1] >= snapshot.fetched_at:
            return
        self._saved = (snapshot.value, snapshot.fetched_at)
        stored: dict[str, JsonValue] = {
            "fetched_at": snapshot.fetched_at.isoformat(),
            "elements": snapshot.value.model_dump(mode="json", by_alias=True),
        }
        try:
            self._ctx.storage.set(SAVED_KEY, stored)
        except StorageError as exc:  # more elements than fit: work without the copy
            log.warning("satellite elements not saved: %s", exc)

    async def update(self, ctx: UpdateContext) -> None:
        self._save()
        elements = self._elements()
        previous = self._forecast
        stale = (
            previous is None
            or previous.elements_key != elements_key(elements)
            or ctx.now >= min(previous.passes_until, previous.track_until)
        )
        if not elements:
            self._forecast = None
            return
        if stale:
            self._forecast = await asyncio.to_thread(
                compute,
                elements,
                self._observer,
                ctx.now,
                min_elevation=self.config.min_elevation,
                visible_only=self.config.visible_only,
                previous=previous,
            )
            ctx.request_render()
        if (
            self.config.notify
            and self._forecast is not None
            and not self._freshness(ctx.now).simulated
        ):
            self._announce(self._forecast, ctx.now)

    def _announce(self, forecast: Forecast, now: datetime) -> None:
        """Raise ``satellite.pass`` once per pass, ``notify_minutes`` before it rises."""
        lead = timedelta(minutes=self.config.notify_minutes)
        names = {s.norad_id: s for s in self._tracked}
        for p in forecast.passes:
            if not now <= p.rise <= now + lead:
                continue
            key = f"satellite:{p.norad_id}:{p.rise:%Y%m%dT%H%M}"
            if key in self._announced or self._ctx is None:
                continue
            self._announced.add(key)
            sat = names.get(p.norad_id)
            name = sat.short if sat else str(p.norad_id)
            detail = f"MAX {round(p.max_elevation)}° {compass_point(p.rise_azimuth)} TO "
            detail += compass_point(p.set_azimuth) + (" VISIBLE" if p.visible else "")
            if sat is not None and sat.radio:
                detail += f" {sat.radio}"
            minutes = max(1, round((p.rise - now).total_seconds() / 60))
            self._ctx.emit_event(
                "satellite.pass",
                f"{name} PASS IN {minutes} MIN"[:48],
                detail=detail[:96],
                dedupe_key=key,
            )

    def state(self) -> dict[str, Any]:
        snapshot = self._sub.snapshot if self._sub is not None else None
        forecast = self._forecast
        elements = {e.norad_id: e for e in self._elements()}
        satellites = []
        for s in self._tracked:
            e = elements.get(s.norad_id)
            satellites.append(
                {
                    "norad_id": s.norad_id,
                    "name": e.name if e else None,
                    "short": _short(s, e),
                    "group": s.group,
                    "downlink_mhz": s.downlink,
                    "uplink_mhz": s.uplink,
                    "mode": s.mode,
                    "elements_epoch": e.epoch.isoformat() if e else None,
                    "missing": snapshot is not None and s.norad_id in snapshot.value.missing,
                    "failed": forecast is not None and s.norad_id in forecast.failed,
                }
            )
        names = {s.norad_id: _short(s, elements.get(s.norad_id)) for s in self._tracked}
        return {
            "satellites": satellites,
            "location_set": self._observer is not None,
            "min_elevation": self.config.min_elevation,
            "visible_only": self.config.visible_only,
            "passes": [_pass_json(p, names.get(p.norad_id, "")) for p in forecast.passes]
            if forecast
            else [],
            "ground_track": [
                {
                    "at": t.at.isoformat(),
                    "latitude": round(t.latitude, 3),
                    "longitude": round(t.longitude, 3),
                    "altitude_km": round(t.altitude_km, 1),
                }
                for t in forecast.track
            ]
            if forecast
            else [],
            "attribution": ATTRIBUTION,
            "simulated": snapshot.simulated if snapshot else False,
            "fetched_at": current[1].isoformat() if (current := self._element_set()) else None,
            "saved_elements": snapshot is None and self._saved is not None,
        }

    # -- pixels ------------------------------------------------------------------------

    def _pages(self, forecast: Forecast, now: datetime) -> list[_Page]:
        pages: list[_Page] = []
        if self.config.show_map and forecast.track:
            pages.append(_Page("map", self._tracked[0]))
        if self._observer is None:
            return [*pages, _Page("noloc")]
        pages += [_Page("next", s) for s in self._tracked if forecast.next_pass(s.norad_id, now)]
        if self.config.show_table and forecast.passes:
            count = min(TABLE_PAGES, -(-len(forecast.passes) // TABLE_ROWS))
            pages += [_Page("table", sub=i) for i in range(count)]
        return pages

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is RenderProfile.MATRIX:
            self._render_matrix(canvas, ctx)
        else:
            self._render_hires(canvas, ctx)
            apply_burn_in_shift(canvas, ctx)

    def _render_hires(self, canvas: Canvas, ctx: RenderContext) -> None:
        """Map, next pass and the list on one page (``satellites_hires``)."""
        style = style_for(ctx)
        paper = ctx.profile is RenderProfile.EINK
        # Paper counts down in minutes: draw it as of the minute.
        at = ctx.now.replace(second=0, microsecond=0) if paper else ctx.now
        hctx = dataclasses.replace(ctx, now=at)
        data = self._freshness(ctx.now)
        current = self._element_set()
        body = draw_page(
            canvas,
            hctx,
            style,
            title="Satellites",
            context=ctx.preferences.location.name if ctx.preferences.location else "",
            footer="Orbital elements: CelesTrak",
            data=data,
            updated=current[1] if current else None,
        )
        if not self._tracked:
            draw_page_notice(canvas, style, body, "Add a satellite", ["In this app's settings"])
            return
        if not data.has_data or self._forecast is None:
            if not draw_page_data_notice(canvas, style, body, data):
                draw_page_notice(canvas, style, body, "Computing orbits")
            return
        elements = {e.norad_id: e for e in self._elements()}
        names = {s.norad_id: _short(s, elements.get(s.norad_id)) for s in self._tracked}
        home = (self._observer.latitude, self._observer.longitude) if self._observer else None
        first = self._tracked[0]
        view = hires.SatView(hctx, self._forecast, names, home, names[first.norad_id], paper)
        hires.draw(canvas, style, body, view)

    def next_change(self, ctx: RenderContext) -> datetime | None:
        """Paper: the next minute (the countdown is in minutes)."""
        return next_minute(ctx.now) if ctx.profile is RenderProfile.EINK else None

    def _render_matrix(self, canvas: Canvas, ctx: RenderContext) -> None:
        if not self._tracked:
            body = draw_frame(canvas, ctx, title="SATELLITES", rule=CAUTION)
            draw_notice(canvas, body, "ADD A SATELLITE", ["IN THIS APP'S SETTINGS"])
            return
        data = self._freshness(ctx.now)
        forecast = self._forecast
        elements = {e.norad_id: e for e in self._elements()}
        if not data.has_data or forecast is None:
            body = draw_frame(canvas, ctx, title="SATELLITES", data=data)
            if not draw_data_notice(canvas, body, data):
                draw_notice(canvas, body, "COMPUTING", ["ORBITS"], color=LABEL)
            return
        pages = self._pages(forecast, ctx.now)
        if not pages:
            body = draw_frame(canvas, ctx, title="SATELLITES", data=data)
            detail = [f"ABOVE {self.config.min_elevation}°", "IN THE NEXT 48 H"]
            draw_notice(canvas, body, "NO PASSES", detail, color=LABEL)
            return
        page = pages[page_index(ctx.now, self.config.page_seconds, len(pages))]
        if page.kind == "noloc":
            body = draw_frame(canvas, ctx, title="PASSES", rule=CAUTION, data=data)
            draw_notice(canvas, body, "SET LOCATION", ["IN THE WEB UI", "UNDER SETTINGS"])
        elif page.kind == "map" and page.satellite is not None:
            self._draw_map(
                canvas, ctx, forecast=forecast, sat=page.satellite, elements=elements, data=data
            )
        elif page.kind == "next" and page.satellite is not None:
            sat = page.satellite
            next_pass = forecast.next_pass(sat.norad_id, ctx.now)
            if next_pass is not None:
                self._draw_next(
                    canvas, ctx, sat=sat, e=elements.get(sat.norad_id), p=next_pass, data=data
                )
        else:
            self._draw_table(
                canvas, ctx, forecast=forecast, elements=elements, page=page.sub, data=data
            )

    def _tle_footer(self, e: Elements | None, now: datetime, data: Freshness) -> tuple[str, RGB]:
        if e is None:
            return "TLE --", LABEL
        if data.simulated:
            return f"TLE {e.epoch:%d %b}".upper(), LABEL
        hours = (now - e.epoch).total_seconds() / 3600
        old = now - e.epoch > OLD_ELEMENTS
        return (f"TLE {tle_age(hours)} OLD" if old else f"TLE {tle_age(hours)}"), (
            CAUTION if old else LABEL
        )

    def _draw_map(
        self,
        canvas: Canvas,
        ctx: RenderContext,
        *,
        forecast: Forecast,
        sat: Satellite,
        elements: dict[int, Elements],
        data: Freshness,
    ) -> None:
        compact = frame_layout(canvas.width, canvas.height).compact
        e = elements.get(sat.norad_id)
        here = position_at(forecast.track, ctx.now)
        position = MISSING
        if here is not None:
            ns = "N" if here.latitude >= 0 else "S"
            ew = "E" if here.longitude >= 0 else "W"
            position = (
                f"{abs(here.latitude):.0f}{ns} {abs(here.longitude):.0f}{ew}"
                if compact
                else f"{abs(here.latitude):.1f}{ns} {abs(here.longitude):.1f}{ew} "
                f"{here.altitude_km:.0f}KM"
            )
        tle, tle_color = self._tle_footer(e, ctx.now, data)
        body = draw_frame(
            canvas,
            ctx,
            title=_short(sat, e),
            context=position if compact else tle,
            footer=position,
            data=data,
            context_color=tle_color,
        )
        home = (self._observer.latitude, self._observer.longitude) if self._observer else None
        draw_map(canvas, body, forecast.track, ctx.now, home)

    def _draw_next(
        self,
        canvas: Canvas,
        ctx: RenderContext,
        *,
        sat: Satellite,
        e: Elements | None,
        p: Pass,
        data: Freshness,
    ) -> None:
        now = ctx.now
        local = ctx.preferences.localize
        hours = ctx.preferences.hour_format
        in_pass = p.rise <= now <= p.set
        compact = frame_layout(canvas.width, canvas.height).compact
        tle, tle_color = self._tle_footer(e, now, data)
        footer = _radio(sat) or f"NORAD {sat.norad_id}"
        body = draw_frame(
            canvas,
            ctx,
            title=_short(sat, e),
            context=tle,
            rule=GOOD if in_pass else (VISIBLE if p.visible else ACCENT),
            footer=footer,
            context_color=tle_color,
            data=data,
        )
        tiny, small = load_font("4x6"), load_font("5x8")
        target = p.set if in_pass else p.rise
        left = countdown((target - now).total_seconds())
        here = p.where(now) if in_pass else None
        top = f"MAX {round(p.max_elevation)}°"
        rise = f"{clock(local(p.rise), hours)} {compass_point(p.rise_azimuth)}"
        setting = f"{compass_point(p.set_azimuth)} {clock(local(p.set), hours)}"
        if compact:
            canvas.text(body.x, body.y, "LOS IN" if in_pass else "AOS IN", tiny, LABEL)
            canvas.text(
                body.right, body.y, top, tiny, VISIBLE if p.visible else TEXT, align=Align.RIGHT
            )
            canvas.text(body.x, body.y + 7, left, load_font("6x10"), GOOD if in_pass else TEXT)
            line = (
                f"AZ{round(here.azimuth)} EL{round(here.elevation)}"
                if here
                else f"{rise}>{compass_point(p.set_azimuth)}"
            )
            canvas.text(body.x, body.y + 18, fit_text(line, tiny, body.width), tiny, LABEL)
            return
        radius = (body.height - 4) // 2
        draw_dome(canvas, (body.x + radius + 1, body.y + radius + 2), radius, p, now)
        x = body.x + 2 * radius + 7
        width = body.right - x
        canvas.text(x, body.y, "IN PASS - LOS IN" if in_pass else "RISES IN", tiny, LABEL)
        big = (
            load_font("9x18B")
            if load_font("9x18B").text_width(left) <= width
            else load_font("7x13B")
        )
        canvas.text(x, body.y + 6, left, big, GOOD if in_pass else TEXT)
        y = body.y + 25
        tx = x + canvas.text(x, y, top, small, TEXT) + 4
        if p.visible:
            canvas.text(tx, y, "VISIBLE", small, VISIBLE)
        y += 10
        if here is not None:
            line = f"AZ {round(here.azimuth)}° EL {round(here.elevation)}°"
            canvas.text(x, y, fit_text(line, small, width), small, GOOD)
        else:
            canvas.text(x, y, rise, tiny, TEXT)
            canvas.text(body.right, y, setting, tiny, LABEL, align=Align.RIGHT)

    def _draw_table(
        self,
        canvas: Canvas,
        ctx: RenderContext,
        *,
        forecast: Forecast,
        elements: dict[int, Elements],
        page: int,
        data: Freshness,
    ) -> None:
        compact = frame_layout(canvas.width, canvas.height).compact
        rows_per_page = 3 if compact else TABLE_ROWS
        passes = forecast.passes[page * rows_per_page : (page + 1) * rows_per_page]
        names = {s.norad_id: _short(s, elements.get(s.norad_id)) for s in self._tracked}
        local = ctx.preferences.localize
        hours = ctx.preferences.hour_format
        body = draw_frame(
            canvas,
            ctx,
            title="PASSES",
            context=f"MIN {self.config.min_elevation}°",
            footer="AMBER: VISIBLE TO THE EYE",
            data=data,
        )
        rows: list[list[str | Cell | None]] = []
        for p in passes:
            color = VISIBLE if p.visible else TEXT
            when = local(p.rise)
            start = (
                clock(when, hours) if compact else f"{when:%a}".upper() + " " + clock(when, hours)
            )
            rows.append(
                [
                    Cell(names.get(p.norad_id, str(p.norad_id)), color),
                    start,
                    Cell(f"{round(p.max_elevation)}°", color),
                ]
            )
        widths = [24, 20, 0] if compact else [40, 46, 0]
        columns = [
            Column(w, a) for w, a in zip(widths, (Align.LEFT, Align.LEFT, Align.RIGHT), strict=True)
        ]
        draw_table(
            canvas,
            body,
            columns,
            rows,
            font=load_font("4x6"),
            row_height=8 if compact else 9,
            gap=3,
        )


def _radio(sat: Satellite) -> str:
    parts = []
    if sat.downlink is not None:
        parts.append(f"↓{sat.downlink:.3f}")
    if sat.uplink is not None:
        parts.append(f"↑{sat.uplink:.3f}")
    return " ".join([*parts, sat.mode or ""]).strip()


PLUGIN = SatellitesApp
