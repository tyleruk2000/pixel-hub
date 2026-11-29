"""View model and matrix screens shared by the mesh apps (Meshtastic, MeshCore).

Screens: ``nodes`` (a paged table by last heard), ``messages`` (with privacy:
text can be hidden per kind), ``summary`` (nodes online, messages per hour, best
DX), ``detail`` (favourite nodes' telemetry) and ``map`` (a radar around home).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from pixelhub.apps.radio_common import (
    GLYPH_COLORS,
    Blip,
    CardMessage,
    Fix,
    Glyph,
    Units,
    age_text,
    distance_text,
    draw_glyph,
    draw_message,
    draw_radar,
    fix_from,
    unit_label,
)
from pixelhub.render import Align, load_font
from pixelhub.sdk import draw_data_notice, draw_frame, draw_notice, frame_layout
from pixelhub.sdk.screen import (
    ACCENT,
    ALERT,
    BAND,
    CAUTION,
    FAINT,
    GOOD,
    LABEL,
    TEXT,
    Rect,
    fit_text,
)
from pixelhub.sdk.widgets import MISSING, draw_bars, draw_page_dots, page_index

if TYPE_CHECKING:
    from pixelhub.providers.mesh import MeshNode, MeshState
    from pixelhub.render import RGB, Canvas
    from pixelhub.sdk import Freshness, Location, RenderContext

RELAY_ROLES = {"ROUTER", "ROUTER_CLIENT", "REPEATER", "ROUTER_LATE", "ROOM", "RELAY"}
SENSOR_ROLES = {"SENSOR"}
TRACKER_ROLES = {"TRACKER", "TAK_TRACKER"}
NICE_RANGES = (2, 5, 10, 25, 50, 100, 200, 500)


@dataclass(frozen=True, slots=True)
class MeshOptions:
    """What the screens need from an app's config."""

    favourites: tuple[str, ...]
    show_channel_text: bool
    show_direct_text: bool
    online_minutes: int
    battery_low: int
    page_seconds: int
    name: str
    """Short app title: ``MESH`` or ``MESHCORE``."""


@dataclass(frozen=True, slots=True)
class NodeRow:
    node: MeshNode
    glyph: Glyph
    fix: Fix | None
    favourite: bool


@dataclass(frozen=True, slots=True)
class MeshView:
    nodes: tuple[NodeRow, ...]
    favourites: tuple[NodeRow, ...]
    messages: tuple[CardMessage, ...]
    online: int
    per_hour: tuple[int, ...]
    dx: NodeRow | None
    has_home: bool
    units: Units
    range_km: float
    gateways: tuple[str, ...]


def node_glyph(node: MeshNode) -> Glyph:
    role = node.role or ""
    if role in RELAY_ROLES:
        return Glyph.RELAY
    if role in SENSOR_ROLES or node.temperature_c is not None:
        return Glyph.WEATHER
    if role in TRACKER_ROLES:
        return Glyph.VEHICLE
    return Glyph.NODE


def is_favourite(node: MeshNode, favourites: tuple[str, ...]) -> bool:
    keys = {node.id.lower(), (node.short_name or "").lower(), (node.long_name or "").lower()}
    return any(f.lower() in keys for f in favourites)


def build_view(
    state: MeshState, options: MeshOptions, home: Location | None, now: datetime, units: Units
) -> MeshView:
    rows = []
    for node in state.nodes:
        fix = fix_from(home, node.latitude, node.longitude)
        rows.append(NodeRow(node, node_glyph(node), fix, is_favourite(node, options.favourites)))
    names = {n.id: n.label for n in state.nodes}
    messages = tuple(
        CardMessage(
            names.get(m.sender, m.sender),
            names.get(m.to, m.to) if m.direct and m.to else ("DM" if m.direct else m.channel),
            m.text
            if (options.show_direct_text if m.direct else options.show_channel_text)
            else None,
            m.at,
            highlight=m.direct,
        )
        for m in state.messages
    )
    cutoff = now - timedelta(minutes=options.online_minutes)
    online = sum(1 for n in state.nodes if n.last_heard >= cutoff)
    with_fix = [r for r in rows if r.fix is not None and r.fix.km > 0.05]  # noqa: PLR2004
    dx = max(with_fix, key=lambda r: r.fix.km if r.fix else 0.0) if with_fix else None
    far = dx.fix.km if dx and dx.fix else 0.0
    range_km = next((float(r) for r in NICE_RANGES if r >= far * 1.05), float(NICE_RANGES[-1]))
    order = {f.lower(): i for i, f in enumerate(options.favourites)}
    favourites = sorted(
        (r for r in rows if r.favourite),
        key=lambda r: min(
            order.get(k, 99)
            for k in (
                r.node.id.lower(),
                (r.node.short_name or "").lower(),
                (r.node.long_name or "").lower(),
            )
        ),
    )
    return MeshView(
        nodes=tuple(rows),
        favourites=tuple(favourites),
        messages=messages,
        online=online,
        per_hour=state.per_hour,
        dx=dx,
        has_home=home is not None,
        units=units,
        range_km=range_km,
        gateways=state.gateways,
    )


def view_json(view: MeshView, now: datetime) -> dict[str, Any]:
    def node(row: NodeRow) -> dict[str, Any]:
        n = row.node
        return {
            "id": n.id,
            "short_name": n.short_name,
            "long_name": n.long_name,
            "role": n.role,
            "last_heard": n.last_heard.isoformat(),
            "snr": n.snr,
            "rssi": n.rssi,
            "hops": n.hops,
            "battery": n.battery,
            "voltage": n.voltage,
            "channel_utilization": n.channel_util,
            "air_util_tx": n.air_util_tx,
            "temperature_c": n.temperature_c,
            "humidity": n.humidity,
            "pressure_hpa": n.pressure_hpa,
            "latitude": n.latitude,
            "longitude": n.longitude,
            "distance_km": round(row.fix.km, 2) if row.fix else None,
            "bearing_deg": round(row.fix.bearing) if row.fix else None,
            "favourite": row.favourite,
        }

    return {
        "nodes": [node(r) for r in view.nodes],
        "online": view.online,
        "messages": [
            {
                "at": m.at.isoformat(),
                "from": m.sender,
                "to": m.target,
                "text": m.text,
                "direct": m.highlight,
            }
            for m in view.messages
        ],
        "messages_per_hour": list(view.per_hour),
        "best_dx": node(view.dx) if view.dx else None,
        "gateways": list(view.gateways),
        "as_of": now.isoformat(),
    }


# -- drawing ------------------------------------------------------------------------------


def battery_text(node: MeshNode) -> str:
    if node.battery is None:
        return MISSING
    return "PWR" if node.powered else f"{node.battery}%"


def battery_color(node: MeshNode, low: int) -> RGB:
    if node.battery is None:
        return FAINT
    if node.powered:
        return LABEL
    return ALERT if node.battery <= low else CAUTION if node.battery <= low * 2 else GOOD


def snr_text(node: MeshNode) -> str:
    return MISSING if node.snr is None else f"{node.snr:.0f}"


def hops_text(node: MeshNode) -> str:
    return MISSING if node.hops is None else f"{node.hops}H"


def draw(
    canvas: Canvas,
    ctx: RenderContext,
    *,
    screen: str,
    view: MeshView | None,
    data: Freshness,
    options: MeshOptions,
) -> None:
    compact = frame_layout(canvas.width, canvas.height).compact
    if view is None:
        body = draw_frame(canvas, ctx, title=options.name, data=data)
        draw_data_notice(canvas, body, data)
        return
    scene = _Scene(canvas, ctx, view, data, options, compact)
    {
        "messages": scene.messages,
        "summary": scene.summary,
        "detail": scene.detail,
        "map": scene.map,
    }.get(screen, scene.nodes)()


@dataclass
class _Scene:
    canvas: Canvas
    ctx: RenderContext
    view: MeshView
    data: Freshness
    options: MeshOptions
    compact: bool

    def frame(self, title: str, context: str = "", footer: str = "", rule: RGB = ACCENT) -> Rect:
        return draw_frame(
            self.canvas,
            self.ctx,
            title=title,
            context=context,
            footer=footer,
            data=self.data,
            rule=rule,
        )

    def _title(self, short: str, full: str) -> str:
        name = self.options.name
        if self.compact:
            return f"{name} {short}" if len(name) <= 4 else name  # noqa: PLR2004
        return f"{name} {full}"

    def nodes(self) -> None:
        canvas, view, compact = self.canvas, self.view, self.compact
        rows = view.nodes
        name = self.options.name
        body = self.frame(
            name if compact else f"{name} NODES",
            f"{len(rows)}" if compact else f"{len(rows)} NODES",
            f"ONLINE {view.online}/{len(rows)} IN {self.options.online_minutes}M",
        )
        if not rows:
            draw_notice(canvas, body, "NO NODES", ["HEARD YET"], color=LABEL)
            return
        tiny = load_font("4x6")
        row_h = 9 if not compact else 8
        per_page = max(1, body.height // row_h)
        pages = math.ceil(len(rows) / per_page)
        page = page_index(self.ctx.now, self.options.page_seconds, pages)
        right = body.right - (3 if pages > 1 else 0)
        for i, row in enumerate(rows[page * per_page : (page + 1) * per_page]):
            y = body.y + i * row_h
            if i % 2 == 1:
                canvas.rect(body.x, y, right - body.x, row_h, BAND, filled=True)
            ty = y + (row_h - 5) // 2
            n = row.node
            label_color = CAUTION if row.favourite else TEXT
            age = age_text(n.last_heard, self.ctx.now)
            if compact:
                canvas.text(body.x, ty, fit_text(n.label.upper(), tiny, 28), tiny, label_color)
                canvas.text(body.x + 44, ty, age, tiny, LABEL, align=Align.RIGHT)
                canvas.text(
                    right,
                    ty,
                    battery_text(n),
                    tiny,
                    battery_color(n, self.options.battery_low),
                    align=Align.RIGHT,
                )
                continue
            draw_glyph(canvas, row.glyph, body.x + 1, ty)
            canvas.text(body.x + 8, ty, fit_text(n.label.upper(), tiny, 34), tiny, label_color)
            canvas.text(body.x + 58, ty, age, tiny, LABEL, align=Align.RIGHT)
            canvas.text(body.x + 74, ty, snr_text(n), tiny, TEXT, align=Align.RIGHT)
            canvas.text(body.x + 88, ty, hops_text(n), tiny, LABEL, align=Align.RIGHT)
            canvas.text(
                right - 1,
                ty,
                battery_text(n),
                tiny,
                battery_color(n, self.options.battery_low),
                align=Align.RIGHT,
            )
        if pages > 1:
            draw_page_dots(canvas, body.right - 1, body.y + 1, pages, page)

    def messages(self) -> None:
        canvas, view, compact = self.canvas, self.view, self.compact
        messages = view.messages
        hidden = sum(1 for m in messages if m.text is None)
        footer = f"{len(messages)} MESSAGES" + (f"  {hidden} HIDDEN" if hidden else "")
        body = self.frame(self._title("MSG", "MESSAGES"), footer=footer)
        if not messages:
            draw_notice(canvas, body, "NO MESSAGES", ["HEARD YET"], color=LABEL)
            return
        per_page = 1 if compact else 2
        pages = math.ceil(len(messages) / per_page)
        page = page_index(self.ctx.now, self.options.page_seconds, pages)
        height = body.height // per_page
        shown = messages[page * per_page : (page + 1) * per_page]
        for i, m in enumerate(shown):
            rect = Rect(body.x, body.y + i * height, body.width - 3, height - 1)
            draw_message(canvas, rect, m, self.ctx.now, accent=CAUTION, lines=2)
            if i == 0 and len(shown) > 1:
                canvas.hline(body.x, rect.bottom, body.width - 3, FAINT)
        if pages > 1:
            draw_page_dots(canvas, body.right - 1, body.y + 1, pages, page)

    def summary(self) -> None:
        canvas, view, compact = self.canvas, self.view, self.compact
        dx = view.dx
        dx_text = (
            f"DX {dx.node.label.upper()} {distance_text(dx.fix.km, view.units, unit=True)}"
            if dx and dx.fix
            else "DX --"
        )
        body = self.frame(
            self.options.name,
            f"{len(view.nodes)} HEARD",
            dx_text,
            rule=GOOD if view.online else ACCENT,
        )
        tiny = load_font("4x6")
        big = load_font("10x20" if not compact else "7x13B")
        x = body.x + 1
        canvas.text(x, body.y + 1, str(view.online), big, TEXT)
        label_y = body.y + big.line_height + 1
        canvas.text(x, label_y, "ONLINE", tiny, LABEL)
        if compact:
            canvas.text(
                body.right,
                body.y + 1,
                f"{self.options.online_minutes}M",
                tiny,
                LABEL,
                align=Align.RIGHT,
            )
            short = (
                f"{dx.node.label.upper()} {distance_text(dx.fix.km, view.units)}"
                if dx and dx.fix
                else "DX --"
            )
            canvas.text(
                body.right, body.y + 9, fit_text(short, tiny, 32), tiny, TEXT, align=Align.RIGHT
            )
            return
        canvas.text(x, label_y + 7, f"IN {self.options.online_minutes}M", tiny, FAINT)
        chart = Rect(body.x + 40, body.y + 8, body.width - 41, body.height - 16)
        canvas.text(chart.x, body.y, "MESSAGES / HOUR", tiny, LABEL)
        hi = max(4.0, float(max(view.per_hour, default=0)))
        values: list[float | None] = [float(v) for v in view.per_hour]
        draw_bars(canvas, chart, values, ACCENT, hi=hi, gap=1)
        canvas.hline(chart.x, chart.bottom, chart.width, FAINT)
        canvas.text(chart.x, chart.bottom + 2, "-24H", tiny, FAINT)
        canvas.text(
            chart.right,
            chart.bottom + 2,
            f"{sum(view.per_hour[-1:])} NOW",
            tiny,
            FAINT,
            align=Align.RIGHT,
        )

    def detail(self) -> None:
        canvas, view, compact = self.canvas, self.view, self.compact
        rows = view.favourites
        name = self.options.name
        if not rows:
            body = self.frame(f"{name} NODE")
            draw_notice(
                canvas, body, "NO FAVOURITES", ["ADD NODE IDS IN", "THE APP SETTINGS"], color=LABEL
            )
            return
        page = page_index(self.ctx.now, self.options.page_seconds, len(rows))
        row = rows[page]
        n = row.node
        heard = age_text(n.last_heard, self.ctx.now)
        where = (
            f"{distance_text(row.fix.km, view.units, unit=True)} {row.fix.compass}"
            if row.fix
            else ""
        )
        body = self.frame(
            n.short_name or name,
            f"{page + 1}/{len(rows)}",
            fit_text(f"{n.long_name or n.id}  {where}".strip().upper(), load_font("4x6"), 400),
        )
        tiny = load_font("4x6")
        title_font = load_font("6x10" if not compact else "5x8")
        color = GLYPH_COLORS[row.glyph]
        draw_glyph(canvas, row.glyph, body.x, body.y + 2)
        canvas.text(
            body.x + 8,
            body.y,
            fit_text((n.long_name or n.label).upper(), title_font, body.width - 30),
            title_font,
            color,
        )
        canvas.text(body.right, body.y + 2, heard, tiny, LABEL, align=Align.RIGHT)
        items: list[tuple[str, str, RGB]] = [
            (
                "BAT",
                battery_text(n) + ("" if n.voltage is None else f" {n.voltage:.2f}V"),
                battery_color(n, self.options.battery_low),
            ),
            ("SNR", f"{snr_text(n)} {hops_text(n)}", TEXT),
            ("CH UTIL", MISSING if n.channel_util is None else f"{n.channel_util:.1f}%", TEXT),
            ("AIR TX", MISSING if n.air_util_tx is None else f"{n.air_util_tx:.1f}%", TEXT),
        ]
        if n.temperature_c is not None or n.humidity is not None or n.pressure_hpa is not None:
            temp = n.temperature_c
            if temp is not None and view.units == "imperial":
                temp = temp * 9 / 5 + 32
            items.insert(
                1,
                (
                    "ENV",
                    " ".join(
                        t
                        for t in (
                            None
                            if temp is None
                            else f"{temp:.1f}{'C' if view.units == 'metric' else 'F'}",
                            None if n.humidity is None else f"{n.humidity:.0f}%",
                            None if n.pressure_hpa is None else f"{n.pressure_hpa:.0f}",
                        )
                        if t
                    ),
                    TEXT,
                ),
            )
        y = body.y + title_font.line_height + 2
        col_w = body.width
        for i, (label, value, ink) in enumerate(items[: (2 if compact else 5)]):
            cx = body.x
            cy = y + i * 7
            if cy + 6 > body.bottom:
                break
            canvas.text(cx, cy, label, tiny, LABEL)
            canvas.text(
                cx + col_w - 3, cy, fit_text(value, tiny, col_w - 28), tiny, ink, align=Align.RIGHT
            )

    def map(self) -> None:
        canvas, view, compact = self.canvas, self.view, self.compact
        located = [r for r in view.nodes if r.fix is not None]
        body = self.frame(
            self._title("MAP", "MAP"),
            f"{len(located)} PLOTTED",
            f"RINGS {distance_text(view.range_km / 2, view.units)}/"
            f"{distance_text(view.range_km, view.units)}{unit_label(view.units)}",
        )
        if not view.has_home:
            draw_notice(canvas, body, "SET LOCATION", ["IN SETTINGS"], color=CAUTION)
            return
        plot = Rect(body.x, body.y, body.height, body.height)
        blips = [Blip(r.fix, GLYPH_COLORS[r.glyph], bright=r.favourite) for r in located if r.fix]
        draw_radar(canvas, plot, blips, view.range_km)
        tiny = load_font("4x6")
        x = plot.right + 3
        dx = view.dx
        dx_value = distance_text(dx.fix.km, view.units) if dx and dx.fix else MISSING
        canvas.text(x, body.y + 1, "DX", tiny, LABEL)
        canvas.text(body.right, body.y + 1, dx_value, tiny, TEXT, align=Align.RIGHT)
        if dx is not None:
            canvas.text(
                x, body.y + 9, fit_text(dx.node.label.upper(), tiny, body.right - x), tiny, TEXT
            )
        if compact:
            return
        canvas.text(x, body.y + 19, "ONLINE", tiny, LABEL)
        canvas.text(body.right, body.y + 19, str(view.online), tiny, TEXT, align=Align.RIGHT)
        canvas.text(x, body.y + 27, "NO POS", tiny, LABEL)
        canvas.text(
            body.right,
            body.y + 27,
            str(len(view.nodes) - len(located)),
            tiny,
            TEXT,
            align=Align.RIGHT,
        )
