"""The APRS app's view model and matrix screens (128x64 reference, 64x32 compact).

``build_view`` turns an ``AprsState`` into what the screens show (distances
from home, filtering by range and age, messages for the owner); the screens
only draw it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Protocol

from pixelhub.apps.radio_common import (
    GLYPH_COLORS,
    Blip,
    CardMessage,
    Fix,
    Glyph,
    Units,
    age_text,
    aprs_glyph,
    base_call,
    distance_text,
    draw_glyph,
    draw_message,
    draw_radar,
    fix_from,
    unit_label,
    watch_matches,
)
from pixelhub.providers.geo import compass_point
from pixelhub.render import Align, load_font
from pixelhub.sdk import draw_data_notice, draw_frame, draw_notice, frame_layout
from pixelhub.sdk.screen import ACCENT, BAND, CAUTION, FAINT, GOOD, LABEL, TEXT, Rect, fit_text
from pixelhub.sdk.widgets import MISSING, draw_page_dots, draw_sparkline, page_index

if TYPE_CHECKING:
    from pixelhub.providers.aprs_log import AprsState, HeardMessage, Station
    from pixelhub.providers.aprs_weather import Weather
    from pixelhub.render import Canvas
    from pixelhub.sdk import Freshness, Location, RenderContext

MS_KMH = 3.6
MS_MPH = 2.236936


class ViewConfig(Protocol):
    @property
    def callsign(self) -> str | None: ...
    @property
    def range_km(self) -> int: ...
    @property
    def watch(self) -> list[str]: ...
    @property
    def show_bulletins(self) -> bool: ...
    @property
    def max_age_min(self) -> int: ...
    @property
    def page_seconds(self) -> int: ...


@dataclass(frozen=True, slots=True)
class StationRow:
    station: Station
    glyph: Glyph
    fix: Fix | None

    @property
    def callsign(self) -> str:
        return self.station.callsign

    @property
    def via(self) -> str:
        return via_text(self.station)


@dataclass(frozen=True, slots=True)
class AprsView:
    owner: str
    stations: tuple[StationRow, ...]
    """Nearby, heard within the age limit, most recent first."""
    weather: tuple[StationRow, ...]
    """Weather stations, nearest first."""
    tracked: tuple[StationRow, ...]
    """The owner's own SSIDs and the watch list, most recent first."""
    messages: tuple[HeardMessage, ...]
    per_minute: tuple[int, ...]
    range_km: int
    units: Units
    has_home: bool
    farthest: StationRow | None
    server: str | None


def via_text(station: Station) -> str:
    parts: list[str] = []
    if station.digis:
        parts.append(f"VIA {station.digis[-1]}")
    if station.q in ("qAC", "qAS", "qAU") or (station.q is None and not station.digis):
        parts.append("NET" if station.q else "DIRECT")
    elif station.igate:
        parts.append(f"IG {station.igate}")
    return " ".join(parts) or "DIRECT"


def build_view(
    state: AprsState,
    config: ViewConfig,
    home: Location | None,
    now: datetime,
    units: Units,
) -> AprsView:
    owner = base_call(config.callsign or "")
    cutoff = now - timedelta(minutes=config.max_age_min)
    nearby: list[StationRow] = []
    weather: list[StationRow] = []
    tracked: list[StationRow] = []
    for station in state.stations:
        if station.last_heard < cutoff:
            continue
        position = station.position
        fix = fix_from(home, position.latitude, position.longitude) if position else None
        glyph = aprs_glyph(*station.symbol) if station.symbol else Glyph.OBJECT
        row = StationRow(station, glyph, fix)
        mine = base_call(station.callsign) == owner or any(
            watch_matches(w, station.callsign) for w in config.watch
        )
        if mine:
            tracked.append(row)
        if station.killed or position is None:
            continue
        in_range = fix is None or fix.km <= config.range_km
        if in_range:
            nearby.append(row)
            if station.weather is not None:
                weather.append(row)
    weather.sort(key=lambda r: r.fix.km if r.fix else 0.0)
    messages = tuple(
        m
        for m in state.messages
        if base_call(m.addressee) == owner
        or (config.show_bulletins and m.kind in ("bulletin", "announcement"))
    )[:12]
    with_fix = [r for r in nearby if r.fix is not None]
    farthest = max(with_fix, key=lambda r: r.fix.km if r.fix else 0.0) if with_fix else None
    return AprsView(
        owner=owner,
        stations=tuple(nearby),
        weather=tuple(weather),
        tracked=tuple(tracked),
        messages=messages,
        per_minute=state.per_minute,
        range_km=config.range_km,
        units=units,
        has_home=home is not None,
        farthest=farthest,
        server=state.server,
    )


def view_json(view: AprsView, state: AprsState) -> dict[str, Any]:
    def station(row: StationRow) -> dict[str, Any]:
        s = row.station
        return {
            "callsign": s.callsign,
            "last_heard": s.last_heard.isoformat(),
            "packets": s.packets,
            "latitude": s.position.latitude if s.position else None,
            "longitude": s.position.longitude if s.position else None,
            "symbol": "".join(s.symbol) if s.symbol else None,
            "class": row.glyph.value,
            "distance_km": round(row.fix.km, 2) if row.fix else None,
            "bearing_deg": round(row.fix.bearing) if row.fix else None,
            "via": row.via,
            "comment": s.comment,
            "status": s.status,
        }

    def wx(row: StationRow) -> dict[str, Any]:
        w = row.station.weather
        return {
            **station(row),
            "temperature_c": w.temperature_c if w else None,
            "wind_direction": w.wind_direction if w else None,
            "wind_speed_ms": w.wind_speed_ms if w else None,
            "gust_ms": w.gust_ms if w else None,
            "humidity": w.humidity if w else None,
            "pressure_hpa": w.pressure_hpa if w else None,
            "rain_1h_mm": w.rain_1h_mm if w else None,
        }

    return {
        "server": state.server,
        "packets": state.packets,
        "stations": [station(r) for r in view.stations],
        "tracked": [station(r) for r in view.tracked],
        "weather": [wx(r) for r in view.weather],
        "messages": [
            {
                "at": m.at.isoformat(),
                "from": m.source,
                "to": m.addressee,
                "text": m.text,
                "kind": m.kind,
            }
            for m in view.messages
        ],
        "packets_per_minute": list(state.per_minute),
    }


# -- drawing ------------------------------------------------------------------------------

TITLES = {
    "stations": ("APRS", "APRS"),
    "messages": ("APRS MESSAGES", "APRS MSG"),
    "weather": ("APRS WEATHER", "APRS WX"),
    "tracker": ("APRS TRACKER", "TRACKER"),
    "map": ("APRS MAP", "APRS MAP"),
}


def draw(
    canvas: Canvas,
    ctx: RenderContext,
    *,
    screen: str,
    view: AprsView | None,
    data: Freshness,
    config: ViewConfig,
) -> None:
    compact = frame_layout(canvas.width, canvas.height).compact
    full, short = TITLES.get(screen, ("APRS", "APRS"))
    title = short if compact else full
    if view is None:
        body = draw_frame(canvas, ctx, title=title, data=data)
        draw_data_notice(canvas, body, data)
        return
    seconds = config.page_seconds
    if screen == "messages":
        _messages(canvas, ctx, view=view, data=data, title=title, seconds=seconds, compact=compact)
    elif screen == "weather":
        _weather(canvas, ctx, view=view, data=data, title=title, seconds=seconds, compact=compact)
    elif screen == "tracker":
        _tracker(canvas, ctx, view=view, data=data, title=title, seconds=seconds, compact=compact)
    elif screen == "map":
        _map(canvas, ctx, view=view, data=data, title=title, compact=compact)
    else:
        _stations(canvas, ctx, view=view, data=data, title=title, seconds=seconds, compact=compact)


def _stations(
    canvas: Canvas,
    ctx: RenderContext,
    *,
    view: AprsView,
    data: Freshness,
    title: str,
    seconds: int,
    compact: bool,
) -> None:
    rows = view.stations
    context = f"{len(rows)} HEARD" if not compact else f"{len(rows)}"
    footer = rows[0].via if rows else f"{view.range_km}{unit_label('metric')} RANGE"
    body = draw_frame(canvas, ctx, title=title, context=context, footer=footer, data=data)
    if not rows:
        draw_notice(canvas, body, "NONE HEARD", ["IN RANGE YET"], color=LABEL)
        return
    tiny = load_font("4x6")
    row_h = 9 if not compact else 8
    per_page = max(1, body.height // row_h)
    pages = (len(rows) + per_page - 1) // per_page
    page = page_index(ctx.now, seconds, pages)
    shown = rows[page * per_page : (page + 1) * per_page]
    right = body.right - (3 if pages > 1 else 0)
    for i, row in enumerate(shown):
        y = body.y + i * row_h
        if i % 2 == 1:
            canvas.rect(body.x, y, right - body.x, row_h, BAND, filled=True)
        ty = y + (row_h - 5) // 2
        draw_glyph(canvas, row.glyph, body.x + 1, ty)
        age = age_text(row.station.last_heard, ctx.now)
        dist = distance_text(row.fix.km if row.fix else None, view.units)
        if compact:
            canvas.text(right - 1, ty, age, tiny, LABEL, align=Align.RIGHT)
            canvas.text(body.x + 47, ty, dist, tiny, TEXT, align=Align.RIGHT)
            call = fit_text(row.callsign, tiny, 30)
            canvas.text(body.x + 7, ty, call, tiny, TEXT)
            continue
        canvas.text(body.x + 8, ty, fit_text(row.callsign, tiny, 40), tiny, TEXT)
        canvas.text(body.x + 70, ty, dist, tiny, TEXT, align=Align.RIGHT)
        compass = row.fix.compass if row.fix else MISSING
        canvas.text(body.x + 74, ty, compass, tiny, LABEL)
        canvas.text(body.x + 85, ty, _heading(row), tiny, FAINT)
        canvas.text(right - 1, ty, age, tiny, LABEL, align=Align.RIGHT)
    if pages > 1:
        draw_page_dots(canvas, body.right - 1, body.y + 1, pages, page)


def _heading(row: StationRow) -> str:
    position = row.station.position
    if position is None or position.speed_kmh is None or position.speed_kmh < 1:
        return ""
    return f"{position.speed_kmh:.0f}"


def _messages(
    canvas: Canvas,
    ctx: RenderContext,
    *,
    view: AprsView,
    data: Freshness,
    title: str,
    seconds: int,
    compact: bool,
) -> None:
    messages = view.messages
    mine = sum(1 for m in messages if base_call(m.addressee) == view.owner)
    footer = f"{mine} FOR {view.owner}" + (
        f"  {len(messages) - mine} BULLETINS" if len(messages) > mine else ""
    )
    body = draw_frame(canvas, ctx, title=title, context=view.owner, footer=footer, data=data)
    if not messages:
        draw_notice(canvas, body, "NO MESSAGES", [f"FOR {view.owner}"], color=LABEL)
        return
    per_page = 1 if compact else 2
    pages = (len(messages) + per_page - 1) // per_page
    page = page_index(ctx.now, seconds, pages)
    height = body.height // per_page
    for i, m in enumerate(messages[page * per_page : (page + 1) * per_page]):
        rect = Rect(body.x, body.y + i * height, body.width - 3, height - 1)
        card = CardMessage(
            m.source,
            m.addressee,
            m.text,
            m.at,
            highlight=base_call(m.addressee) == view.owner,
        )
        draw_message(canvas, rect, card, ctx.now, accent=CAUTION, lines=2)
        if i == 0 and per_page > 1:
            canvas.hline(body.x, rect.bottom, body.width - 3, FAINT)
    if pages > 1:
        draw_page_dots(canvas, body.right - 1, body.y + 1, pages, page)


def wind_text(w: Weather, units: Units) -> str:
    if w.wind_speed_ms is None:
        return MISSING
    factor = MS_KMH if units == "metric" else MS_MPH
    speed = f"{w.wind_speed_ms * factor:.0f}"
    if w.wind_direction is None:
        return speed
    return f"{compass_point(w.wind_direction)} {speed}"


def temp_text(w: Weather, units: Units) -> str:
    if w.temperature_c is None:
        return MISSING
    value = w.temperature_c if units == "metric" else w.temperature_c * 9 / 5 + 32
    return f"{value:.0f}"


def _weather(
    canvas: Canvas,
    ctx: RenderContext,
    *,
    view: AprsView,
    data: Freshness,
    title: str,
    seconds: int,
    compact: bool,
) -> None:
    rows = view.weather[:4]
    context = f"{len(view.weather)} WX" if view.weather else ""
    footer = ""
    if rows:
        page = page_index(ctx.now, seconds, len(rows))
        row = rows[page]
        footer = f"{row.callsign}  {age_text(row.station.weather_at, ctx.now)} OLD"
    body = draw_frame(canvas, ctx, title=title, context=context, footer=footer, data=data)
    if not rows:
        draw_notice(canvas, body, "NO WEATHER", ["STATIONS IN RANGE"], color=LABEL)
        return
    w = row.station.weather
    if w is None:  # pragma: no cover - filtered in build_view
        return
    tiny = load_font("4x6")
    big = load_font("7x13B" if not compact else "6x10")
    units = view.units
    where = (
        f"{distance_text(row.fix.km, units, unit=True)} {row.fix.compass}" if row.fix else MISSING
    )
    if compact:
        canvas.text(body.x, body.y, fit_text(row.callsign, tiny, 36), tiny, TEXT)
        canvas.text(body.right, body.y, where, tiny, LABEL, align=Align.RIGHT)
        x = body.x + canvas.text(body.x, body.y + 8, temp_text(w, units), big, TEXT)
        canvas.text(x + 1, body.y + 8, "C" if units == "metric" else "F", tiny, LABEL)
        canvas.text(body.right, body.y + 8, wind_text(w, units), tiny, TEXT, align=Align.RIGHT)
        pressure = f"{w.pressure_hpa:.0f}" if w.pressure_hpa is not None else MISSING
        canvas.text(body.right, body.y + 15, pressure, tiny, LABEL, align=Align.RIGHT)
        return
    draw_glyph(canvas, Glyph.WEATHER, body.x, body.y)
    canvas.text(body.x + 7, body.y, fit_text(row.callsign, tiny, 50), tiny, TEXT)
    canvas.text(body.right - 3, body.y, where, tiny, LABEL, align=Align.RIGHT)
    y = body.y + 10
    x = body.x + canvas.text(body.x, y, temp_text(w, units), big, TEXT)
    canvas.text(x + 1, y, "C" if units == "metric" else "F", tiny, LABEL)
    canvas.text(body.x, y + 16, "TEMP", tiny, LABEL)
    speed = "KMH" if units == "metric" else "MPH"
    gust = w.gust_ms * (MS_KMH if units == "metric" else MS_MPH) if w.gust_ms is not None else None
    rain = w.rain_1h_mm
    rows_text = (
        ("WIND", wind_text(w, units) + ("" if w.wind_speed_ms is None else f" {speed}")),
        ("GUST", MISSING if gust is None else f"{gust:.0f}"),
        ("HUM", MISSING if w.humidity is None else f"{w.humidity}%"),
        ("PRES", MISSING if w.pressure_hpa is None else f"{w.pressure_hpa:.0f}"),
        (
            "RAIN",
            MISSING
            if rain is None
            else f"{rain:.1f}"
            if units == "metric"
            else f"{rain / 25.4:.2f}",
        ),
    )
    lx = body.x + 46
    for i, (label, value) in enumerate(rows_text):
        ry = y - 1 + i * 7
        if ry + 6 > body.bottom:
            break
        canvas.text(lx, ry, label, tiny, LABEL)
        canvas.text(body.right - 3, ry, value, tiny, TEXT, align=Align.RIGHT)
    if len(rows) > 1:
        draw_page_dots(canvas, body.right - 1, body.y + 10, len(rows), page)


def _tracker(
    canvas: Canvas,
    ctx: RenderContext,
    *,
    view: AprsView,
    data: Freshness,
    title: str,
    seconds: int,
    compact: bool,
) -> None:
    rows = view.tracked
    if not rows:
        body = draw_frame(canvas, ctx, title=title, context=view.owner, data=data)
        draw_notice(canvas, body, "NOT HEARD", [f"{view.owner}* OR WATCH LIST"], color=LABEL)
        return
    page = page_index(ctx.now, seconds, len(rows))
    row = rows[page]
    s = row.station
    footer = fit_text(s.comment or s.status or row.via, load_font("4x6"), 400)
    body = draw_frame(
        canvas, ctx, title=title, context=f"{page + 1}/{len(rows)}", footer=footer, data=data
    )
    tiny = load_font("4x6")
    name_font = load_font("6x10" if not compact else "5x8")
    color = GLYPH_COLORS[row.glyph]
    draw_glyph(canvas, row.glyph, body.x, body.y + (2 if not compact else 1))
    canvas.text(
        body.x + 8, body.y, fit_text(s.callsign, name_font, body.width - 8), name_font, color
    )
    y = body.y + name_font.line_height + 1
    heard = f"HEARD {age_text(s.last_heard, ctx.now)} AGO"
    canvas.text(
        body.x, y, heard, tiny, GOOD if ctx.now - s.last_heard < timedelta(minutes=30) else LABEL
    )
    where = (
        f"{distance_text(row.fix.km, view.units, unit=True)} {row.fix.compass}"
        if row.fix
        else ("NO POSITION" if s.position is None else MISSING)
    )
    canvas.text(body.right, y, where, tiny, TEXT, align=Align.RIGHT)
    y += tiny.line_height + 1
    canvas.text(body.x, y, fit_text(row.via, tiny, body.width), tiny, LABEL)
    if compact:
        return
    y += tiny.line_height + 1
    p = s.position
    if p is not None and p.speed_kmh is not None and p.speed_kmh >= 1:
        factor = 1.0 if view.units == "metric" else 1 / 1.609344
        unit = "KMH" if view.units == "metric" else "MPH"
        course = f" {p.course:03d}" if p.course is not None else ""
        canvas.text(body.x, y, f"{p.speed_kmh * factor:.0f} {unit}{course}", tiny, TEXT)
    elif s.mice_message:
        canvas.text(body.x, y, s.mice_message.upper(), tiny, TEXT)
    if p is not None and p.altitude_m is not None:
        alt = p.altitude_m if view.units == "metric" else p.altitude_m / 0.3048
        canvas.text(
            body.right,
            y,
            f"ALT {alt:.0f}{'M' if view.units == 'metric' else 'FT'}",
            tiny,
            LABEL,
            align=Align.RIGHT,
        )
    if len(rows) > 1:
        draw_page_dots(canvas, body.right - 1, body.bottom - 2 * len(rows), len(rows), page)


def _map(
    canvas: Canvas,
    ctx: RenderContext,
    *,
    view: AprsView,
    data: Freshness,
    title: str,
    compact: bool,
) -> None:
    footer = f"RINGS {view.range_km // 2}/{view.range_km}{unit_label('metric')}"
    body = draw_frame(
        canvas, ctx, title=title, context=f"{len(view.stations)} STN", footer=footer, data=data
    )
    if not view.has_home:
        draw_notice(canvas, body, "SET LOCATION", ["IN SETTINGS"], color=CAUTION)
        return
    size = body.height
    plot = Rect(body.x, body.y, size, size)
    blips = [
        Blip(
            r.fix,
            GLYPH_COLORS[r.glyph],
            bright=r.station.callsign in {t.callsign for t in view.tracked},
        )
        for r in view.stations
        if r.fix is not None
    ]
    draw_radar(canvas, plot, blips, float(view.range_km))
    tiny = load_font("4x6")
    x = plot.right + 3
    width = body.right - x
    far = view.farthest
    if compact:
        canvas.text(body.right, body.y + 1, f"{len(view.stations)}", tiny, TEXT, align=Align.RIGHT)
        canvas.text(x, body.y + 1, "STN", tiny, LABEL)
        far_text = distance_text(far.fix.km, view.units) if far and far.fix else MISSING
        canvas.text(x, body.y + 9, "MAX", tiny, LABEL)
        canvas.text(body.right, body.y + 9, far_text, tiny, TEXT, align=Align.RIGHT)
        return
    canvas.text(x, body.y, "FARTHEST", tiny, LABEL)
    if far is not None and far.fix is not None:
        canvas.text(x, body.y + 7, fit_text(far.callsign, tiny, width - 20), tiny, TEXT)
        canvas.text(
            body.right,
            body.y + 7,
            distance_text(far.fix.km, view.units, unit=True),
            tiny,
            TEXT,
            align=Align.RIGHT,
        )
    else:
        canvas.text(x, body.y + 7, MISSING, tiny, TEXT)
    total = sum(view.per_minute[-10:])
    canvas.text(x, body.y + 17, "PKTS 10M", tiny, LABEL)
    canvas.text(body.right, body.y + 17, str(total), tiny, TEXT, align=Align.RIGHT)
    spark = Rect(x, body.y + 26, width, body.bottom - (body.y + 26) - 7)
    values: list[float | None] = [float(v) for v in view.per_minute]
    canvas.hline(spark.x, spark.bottom, spark.width, FAINT)
    if values:
        draw_sparkline(canvas, spark, values, ACCENT, lo=0)
    canvas.text(x, spark.bottom + 2, "-60M", tiny, FAINT)
    canvas.text(body.right, spark.bottom + 2, "NOW", tiny, FAINT, align=Align.RIGHT)
