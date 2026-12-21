"""The aircraft app's ``track`` page: one tracked flight on a map, for paper and screens.

A small header (flight, callsign, airline, registration; when it was seen), a large
headline ("Papa lands in ~2 h 55", "Papa landed at 12:41"), the map as the hero
(Natural Earth countries, the great-circle route flown solid and to go dashed, the
airports, the aircraft as a small side profile facing its way, a few city names,
north), and a row of facts below. Paper rounds the estimate up to five minutes and
shows clock times rather than ages, so the page changes only with new data or every
five minutes. ``draw_matrix`` is the 128x64 version.
"""

from __future__ import annotations

import math
from datetime import timedelta
from typing import TYPE_CHECKING

from pixelhub.apps.aircraft_profiles import fit_length, profile_for, render
from pixelhub.apps.aircraft_sky import FEET_PER_M, Units
from pixelhub.apps.aircraft_status import ACCENTS, CIVIL
from pixelhub.apps.aircraft_track import ON_TIME_MIN, Status
from pixelhub.providers.airlines import airline_for
from pixelhub.providers.geo import KM_PER_NM
from pixelhub.render import Align
from pixelhub.sdk import load_font
from pixelhub.sdk.data import DataState, format_age
from pixelhub.sdk.hires import (
    Metrics,
    Style,
    cap,
    draw_fitted,
    draw_text,
    fit_size,
    weight_for,
    width_of,
    wrap,
)
from pixelhub.sdk.labels import LabelRequest, place_labels
from pixelhub.sdk.maplayer import draw_basemap, draw_places
from pixelhub.sdk.mapping import EquirectView, fit_equirect, great_circle
from pixelhub.sdk.page import chip, clock_text, updated_text
from pixelhub.sdk.screen import FAINT, LABEL, TEXT, Rect, fit_text
from pixelhub.sdk.vector import Pen, mix

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.render import RGB, Canvas
    from pixelhub.sdk.context import RenderContext
    from pixelhub.sdk.data import Freshness

MILES_PER_KM = 0.621371
DETAIL_SPAN = 28.0
"""Views spanning fewer degrees than this use the 1:50m basemap."""
ROUTE: RGB = (255, 176, 0)
LEVEL_FPM = 300
"""Vertical rate (ft/min) beyond which the aircraft is climbing or descending."""
MAX_DELAY_SHOWN = 180
"""A bigger difference from the schedule is more likely another day's flight: not shown."""


# -- words --------------------------------------------------------------------------------------


def duration(minutes: float, *, paper: bool) -> str:
    """``2 h 55`` or ``45 min``; paper rounds up to five minutes (never early)."""
    m = max(1, math.ceil(minutes / 5) * 5 if paper else round(minutes))
    return f"{m // 60} h {m % 60:02d}" if m >= 60 else f"{m} min"  # noqa: PLR2004


def headline(st: Status, ctx: RenderContext, *, paper: bool) -> tuple[str, bool]:  # noqa: PLR0911
    """The sentence at the top and whether it holds an estimate."""
    f, name = st.flight, st.flight.name
    # Paper counts from the start of the five-minute window so the page holds until the
    # next scheduled refresh (``next_change``); rounding up keeps it never early.
    now = (
        ctx.now
        - timedelta(
            minutes=ctx.now.minute % 5, seconds=ctx.now.second, microseconds=ctx.now.microsecond
        )
        if paper
        else ctx.now
    )
    if st.phase == "landed" and st.landed_at is not None:
        verb = "landed" if f.verb == "lands" else "arrived"
        return f"{name} {verb} at {clock_text(st.landed_at, ctx)}", False
    if st.phase == "airborne" and st.eta is not None and st.seen_at is not None:
        return (
            f"{name} {f.verb} in ~{duration((st.eta - now).total_seconds() / 60, paper=paper)}",
            True,
        )
    if st.phase == "airborne":
        return f"{name} is in the air", False
    if st.departs is not None and st.departs > now:
        return (
            f"{name} departs in {duration((st.departs - now).total_seconds() / 60, paper=paper)}",
            False,
        )
    if st.phase == "ground":
        where = st.route.origin.code if st.route else ""
        return f"{name} is on the ground {('at ' + where) if where else ''}".strip(), False
    if st.phase == "lost" and st.seen_at is not None:
        return f"{name} last seen at {clock_text(st.seen_at, ctx)}", False
    return f"Looking for {name}", False


def distance_text(km: float, units: Units) -> str:
    if units == "imperial":
        return f"{km * MILES_PER_KM:,.0f} mi"
    return f"{km:,.0f} km"


def facts(st: Status, ctx: RenderContext, units: Units) -> tuple[list[str], list[str]]:
    """Two short lines on the left (route and times; altitude, speed, phase, delay) and
    two on the right (distances; where it is)."""
    left: list[str] = []
    route = st.route
    if route is not None:
        dep = st.departed_at or st.departs
        arr = st.landed_at or st.eta
        o = f"{_city(route.origin)}{(' ' + clock_text(dep, ctx)) if dep else ''}"
        estimated = " EST" if arr is not None and arr is st.eta else ""
        d = f"{_city(route.destination)}{(' ' + clock_text(arr, ctx)) if arr else ''}{estimated}"
        left.append(f"{o} → {d}")
    a = st.aircraft
    if a is not None and st.phase in {"airborne", "lost"}:
        parts = []
        if a.altitude_ft is not None:
            parts.append(
                f"{round(a.altitude_ft, -2):,} ft"
                if units == "imperial"
                else f"{round(a.altitude_ft / FEET_PER_M, -1):,.0f} m"
            )
        if a.ground_speed_kt is not None:
            kmh = a.ground_speed_kt * KM_PER_NM
            parts.append(
                f"{kmh * MILES_PER_KM:,.0f} mph" if units == "imperial" else f"{kmh:,.0f} km/h"
            )
        rate = a.vertical_rate_fpm
        parts.append(
            "--"
            if rate is None
            else "climbing"
            if rate >= LEVEL_FPM
            else "descending"
            if rate <= -LEVEL_FPM
            else "in level flight"
        )
        if st.delay_min is not None and abs(st.delay_min) <= MAX_DELAY_SHOWN:
            late = st.delay_min
            parts.append(
                "on time"
                if abs(late) < ON_TIME_MIN
                else f"{abs(late)} min {'early' if late < 0 else 'late'}"
            )
        left.append(" · ".join(parts))
    right: list[str] = []
    if st.flown_km is not None and st.left_km is not None and route is not None:
        if st.phase == "landed":
            right.append(f"{distance_text(st.flown_km, units)} flown")
        else:
            right.append(
                f"{distance_text(st.flown_km, units)} flown · "
                f"{distance_text(st.left_km, units)} to {_city(route.destination)}"
            )
    if st.near:
        right.append(st.near)
    return left, right


def _city(airport: object) -> str:
    city = getattr(airport, "city", None) or getattr(airport, "code", "")
    return str(city).title() if str(city).isupper() else str(city)


def identity_line(st: Status) -> str:
    f = st.flight
    parts = [f"Flight {' '.join(f.flight.upper().split())}"]
    a = st.aircraft
    callsign = a.callsign if a else (f.ident.value.upper() if f.ident.kind == "callsign" else None)
    if callsign and callsign.replace(" ", "") != f.flight.upper().replace(" ", ""):
        parts.append(callsign)
    airline = airline_for(callsign)
    if airline:
        parts.append(airline)
    if a is not None and a.registration:
        parts.append(a.registration)
    return " · ".join(parts)


def swatch(st: Status) -> RGB | None:
    callsign = st.aircraft.callsign if st.aircraft else None
    colour = ACCENTS.get((callsign or "")[:3]) if callsign and callsign[3:4].isdigit() else None
    return None if colour == CIVIL else colour


# -- the page -------------------------------------------------------------------------------------


def _identity_rows(identity: str, size: int, width: int) -> list[str]:
    """Keep related fields intact when the timestamp needs its own row."""
    fields = identity.split(" · ")
    if width_of(identity, size, "semibold") <= width:
        return [identity]
    split = min(2, len(fields) - 1)
    return [" · ".join(fields[:split]), " · ".join(fields[split:])] if split else [identity]


def draw(
    canvas: Canvas,
    style: Style,
    ctx: RenderContext,
    st: Status,
    data: Freshness,
    *,
    units: Units,
    fetched_at: datetime | None,
) -> None:
    canvas.fill(style.background)
    m = Metrics.of(canvas.width, canvas.height)
    paper = style.eink
    label = m.label_for(style) if paper else m.small
    x0, x1 = m.margin, canvas.width - m.margin
    y = m.margin + cap(label)
    identity = identity_line(st).upper()
    if m.tall:
        for line in _identity_rows(identity, label, x1 - x0):
            draw_fitted(
                canvas,
                style,
                x0,
                y,
                line,
                width=x1 - x0,
                size=label,
                color=style.muted,
                weight="semibold",
            )
            y += cap(label) + m.gap
        _, y = _stamp(canvas, style, ctx, st, data, fetched_at, (x1, y), label)
    else:
        right, y = _stamp(canvas, style, ctx, st, data, fetched_at, (x1, y), label)
        draw_fitted(
            canvas,
            style,
            x0,
            y,
            identity,
            width=right - x0 - m.gap * 2,
            size=label,
            color=style.muted,
            weight="semibold",
        )
    text, estimate = headline(st, ctx, paper=paper)
    est_w = width_of("EST", label, "semibold") + m.gap * 2 if estimate else 0
    wanted = round(m.em * (2.0 if not m.tall else 1.9))
    lines = [text]
    big = fit_size(text, x1 - x0 - est_w, max_size=wanted, min_size=m.em, weight="semibold")
    if m.tall and big < wanted * 0.8:  # narrow: two lines at a larger size
        # Fit the complete sentence. Cropping a third line can lose the ETA.
        width = x1 - x0 - est_w
        big = min(
            fit_size(word, width, max_size=wanted, weight="semibold") for word in text.split()
        )
        lines = wrap(text, big, width, "semibold")
        while len(lines) > 2 and big > m.em:  # noqa: PLR2004
            big -= 1
            lines = wrap(text, big, width, "semibold")
    for line in lines:
        y += m.gap + cap(big)
        used = draw_text(canvas, style, x0, y, line, size=big, weight="semibold")
    if estimate:
        chip(
            canvas,
            style,
            x0 + used + m.gap + est_w - m.gap,
            y,
            "EST",
            size=label,
            tone=style.muted if not paper else style.text,
        )
    left, rightf = facts(st, ctx, units)
    size = m.label_for(style) if paper else round(m.em * 0.85)
    top = y + m.gap * 2
    if m.wide:  # a strip: the facts in a column beside the map
        column = round((x1 - x0) * 0.36)
        map_rect = Rect(
            x0 + column + m.gap * 2,
            top,
            x1 - x0 - column - m.gap * 2,
            canvas.height - m.margin - top,
        )
        _map(canvas, style, map_rect, st)
        _footer(
            canvas,
            style,
            Rect(x0, top, column, map_rect.height),
            left,
            rightf,
            tall=True,
            size=m.em,
        )
        return
    rows = max(len(left), len(rightf)) if not m.tall else len(left) + len(rightf)
    foot_h = rows * (cap(size) + m.gap) + m.gap
    bottom = canvas.height - m.margin - foot_h
    height = max(m.em * 3, bottom - top)
    if m.tall:
        height = min(height, round((x1 - x0) * 1.15))
    map_rect = Rect(x0, top, x1 - x0, height)
    _map(canvas, style, map_rect, st)
    foot = Rect(
        x0, map_rect.bottom + m.gap, x1 - x0, canvas.height - m.margin - map_rect.bottom - m.gap
    )
    _footer(canvas, style, foot, left, rightf, tall=m.tall)


def _stamp(  # noqa: PLR0917
    canvas: Canvas,
    style: Style,
    ctx: RenderContext,
    st: Status,
    data: Freshness,
    fetched_at: datetime | None,
    at: tuple[int, int],
    size: int,
) -> tuple[int, int]:
    """Right of the header: when last seen and updated (clock times on paper); stale/sim chips."""
    right, y = at
    m = Metrics.of(canvas.width, canvas.height)
    if data.simulated:
        right = chip(canvas, style, right, y, "SIM", size=size, tone=style.sim) - m.gap // 2
    if data.state is DataState.STALE and data.age is not None:
        right = (
            chip(
                canvas,
                style,
                right,
                y,
                f"STALE {format_age(data.age)}",
                size=size,
                tone=style.caution,
                solid=True,
            )
            - m.gap // 2
        )
    parts = []
    if st.seen_at is not None and st.phase != "landed":
        parts.append(
            f"Seen {clock_text(st.seen_at, ctx)}"
            if style.eink
            else f"Seen {format_age(ctx.now - st.seen_at).lower()} ago"
        )
    parts.append(updated_text(fetched_at, ctx))
    text = " · ".join(parts)
    if (
        m.tall
        and len(parts) > 1
        and width_of(text, size, weight_for(style, size, "regular")) > right - m.margin
    ):
        draw_text(
            canvas, style, right, y, parts[0], size=size, color=style.muted, align=Align.RIGHT
        )
        y += cap(size) + m.gap
        right, text = at[0], parts[-1]
    w = draw_text(canvas, style, right, y, text, size=size, color=style.muted, align=Align.RIGHT)
    return right - w, y


def view_for(st: Status, rect: Rect, pad: float) -> tuple[EquirectView, list[tuple[float, float]]]:
    """The map view (fitted to the route and the aircraft) and the route's arc."""
    points: list[tuple[float, float]] = []
    arc: list[tuple[float, float]] = []
    if st.route is not None:
        o, d = st.route.origin, st.route.destination
        arc = great_circle((o.latitude, o.longitude), (d.latitude, d.longitude), 96)
        points += arc
    if st.aircraft is not None:
        points.append((st.aircraft.latitude, st.aircraft.longitude))
    if not points:
        points = [(30.0, 0.0)]
    return fit_equirect(points, rect, pad=pad, min_span=14.0), arc


def _map(canvas: Canvas, style: Style, rect: Rect, st: Status) -> None:  # noqa: PLR0912
    m = Metrics.of(canvas.width, canvas.height)
    paper = style.eink
    view, arc = view_for(st, rect, pad=m.em * 2.2)
    span = rect.height / view.scale
    draw_basemap(canvas, style, rect, view, scale="50m" if span < DETAIL_SPAN else "110m")
    if paper:
        canvas.rect(rect.x, rect.y, rect.width, rect.height, style.text)
    pts = [view.xy(*p) for p in arc]
    a = st.aircraft
    plane = view.xy(a.latitude, a.longitude) if a is not None else None
    split = 0
    if plane is not None and pts and st.phase != "landed":
        split = min(range(len(pts)), key=lambda i: math.dist(pts[i], plane))
    elif st.phase == "landed":
        split = len(pts) - 1
    ink = style.text if paper else ROUTE
    later = style.text if paper else mix(style.panel, ROUTE, 0.55)
    obstacles: list[Rect] = []
    with Pen(canvas, style, rect) as pen:
        if pts:
            done = [
                *pts[: split + 1],
                *([plane] if plane and st.phase not in {"landed"} and split else []),
            ]
            if len(done) > 1:
                pen.line(done, ink, 3.0 if paper else 2.5)
            rest = pts[split:]
            for i in range(0, len(rest) - 1, 2):
                pen.line([rest[i], rest[i + 1]], later, 2.2 if paper else 1.5)
            for i, (px, py) in enumerate((pts[0], pts[-1])):
                obstacles.append(Rect(round(px) - 8, round(py) - 8, 17, 17))
                if i == 0:
                    pen.circle(px, py, 4.5, fill=ink)
                else:
                    pen.circle(
                        px,
                        py,
                        6.0,
                        fill=style.background if paper else style.panel,
                        outline=ink,
                        width=2,
                    )
                    pen.circle(px, py, 1.8, fill=ink)
            obstacles += [Rect(round(x) - 6, round(y) - 6, 12, 12) for x, y in pts[::4]]
    if plane is not None and (st.phase in {"airborne", "lost"} or st.route is None):
        # On the ground at an airport the marker says it: a profile would hide the code.
        obstacles.append(_plane(canvas, style, st, at=plane, pts=pts, split=split))
    labels = []
    if st.route is not None:
        size = round(m.em * 1.05)
        for code, (px, py) in (
            (st.route.origin.code, pts[0]),
            (st.route.destination.code, pts[-1]),
        ):
            labels.append(
                (code, LabelRequest(px, py, width_of(code, size, "semibold") + 4, cap(size) + 6))
            )
        boxes = place_labels([r for _, r in labels], rect.inset(2, 2), gap=8, obstacles=obstacles)
        for i, box in enumerate(boxes):  # crowded by the aircraft: try a little farther out
            if box is None:
                taken = [*obstacles, *(b for b in boxes if b is not None)]
                boxes[i] = place_labels(
                    [labels[i][1]], rect.inset(2, 2), gap=round(m.em * 1.6), obstacles=taken
                )[0]
        for (code, _), box in zip(labels, boxes, strict=True):
            if box is not None:
                if paper:
                    canvas.rect(box.x, box.y, box.width, box.height, style.background, filled=True)
                draw_text(
                    canvas,
                    style,
                    box.x + 2,
                    box.y + 3 + cap(size),
                    code,
                    size=size,
                    weight="semibold",
                )
                obstacles.append(box.inset(-3, -3))
    small = m.label_for(style) if paper else max(10, round(m.em * 0.6))
    draw_places(
        canvas,
        style,
        rect,
        view,
        size=small,
        limit=6 if m.tall or style.eink else 10,
        obstacles=[*obstacles, Rect(rect.right - m.em * 2, rect.y, m.em * 2, m.em * 2)],
        scale="110m",
    )
    _north(canvas, style, rect)


def _plane(
    canvas: Canvas,
    style: Style,
    st: Status,
    *,
    at: tuple[float, float],
    pts: list[tuple[float, float]],
    split: int,
) -> Rect:
    """The aircraft as a small side profile at its position, facing its way on the map."""
    m = Metrics.of(canvas.width, canvas.height)
    a = st.aircraft
    assert a is not None  # noqa: S101 - only called with an aircraft
    nxt = (
        pts[min(len(pts) - 1, split + 2)]
        if pts
        else (at[0] + (1 if (a.track_deg or 90) < 180 else -1), at[1])  # noqa: PLR2004
    )
    right = nxt[0] >= at[0]
    profile = profile_for(a)
    length = fit_length(profile, round(m.em * 4.2), round(m.em * 1.6))
    image = render(profile, length, swatch(st), paper=style.eink, facing_right=right)
    x, y = round(at[0] - image.width / 2), round(at[1] - image.height * 0.62)
    if not style.eink:
        with Pen(canvas, style, Rect(round(at[0]) - 6, round(at[1]) - 6, 13, 13)) as pen:
            pen.circle(at[0], at[1], 3, fill=ROUTE)
    canvas.image.paste(image, (x, y), image)
    return Rect(x, y, image.width, image.height)


def _north(canvas: Canvas, style: Style, rect: Rect) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    size = m.label_for(style) if style.eink else m.small
    cx, top = rect.right - m.em, rect.y + m.gap
    ink = style.text if style.eink else style.muted
    with Pen(canvas, style, Rect(cx - 10, top, 21, m.em * 2)) as pen:
        h = m.em * 0.9
        pen.polygon(
            [
                (cx, top + 2),
                (cx - h * 0.32, top + h),
                (cx, top + h * 0.78),
                (cx + h * 0.32, top + h),
            ],
            fill=ink,
        )
    draw_text(
        canvas,
        style,
        cx,
        round(top + m.em * 0.9 + m.gap + cap(size)),
        "N",
        size=size,
        color=ink,
        weight="semibold",
        align=Align.CENTER,
    )


def _footer(
    canvas: Canvas,
    style: Style,
    rect: Rect,
    left: list[str],
    right: list[str],
    *,
    tall: bool,
    size: int | None = None,
) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    size = size or (m.label_for(style) if style.eink else round(m.em * 0.85))
    canvas.hline(rect.x, rect.y, rect.width, style.text if style.eink else style.border)
    y = rect.y + m.gap + cap(size)
    if tall:
        lines = [*left, *right]
        if m.tall:
            # Use the space below a height-limited map for full-size readings.
            expanded = [part for line in lines for part in line.split(" · ")]
            if len(expanded) * (cap(m.title) + m.gap) + m.gap <= rect.height:
                size, lines = m.title, expanded
                y = rect.y + m.gap + cap(size)
        for i, line in enumerate(lines):
            draw_fitted(
                canvas,
                style,
                rect.x,
                y,
                line,
                width=rect.width,
                size=size,
                color=style.text if i == 0 else style.muted,
                weight="semibold" if m.tall and style.eink and i == 0 else "regular",
            )
            y += cap(size) + m.gap
        return
    half = rect.width // 2
    for i in range(max(len(left), len(right))):
        tone = style.text if i == 0 else style.muted
        if i < len(left):
            draw_fitted(
                canvas, style, rect.x, y, left[i], width=half + half // 3, size=size, color=tone
            )
        if i < len(right):
            draw_fitted(
                canvas,
                style,
                rect.right,
                y,
                right[i],
                width=half - half // 3 - m.gap,
                size=size,
                color=tone,
                align=Align.RIGHT,
            )
        y += cap(size) + m.gap


# -- the LED matrix ------------------------------------------------------------------------------


def draw_matrix(canvas: Canvas, body: Rect, st: Status, now: datetime) -> None:
    """A headline, a small arc between the airports with the aircraft on it, time left."""
    small, tiny = load_font("5x8"), load_font("4x6")
    words = st.flight.name.upper()
    if st.eta is not None:
        minutes = max(1, round((st.eta - now).total_seconds() / 60))
        words += f" ~{minutes // 60}H{minutes % 60:02d}" if minutes >= 60 else f" ~{minutes}M"  # noqa: PLR2004
    elif st.phase == "landed":
        words += " LANDED"
    canvas.text(body.x, body.y, fit_text(words, small, body.width), small, TEXT)
    if st.route is None:
        return
    codes = (st.route.origin.code, st.route.destination.code)
    base = body.bottom - tiny.line_height - 2
    canvas.text(body.x, body.bottom - tiny.line_height, codes[0], tiny, LABEL)
    canvas.text(
        body.right, body.bottom - tiny.line_height, codes[1], tiny, LABEL, align=Align.RIGHT
    )
    x0, x1 = body.x + 6, body.right - 6
    height = max(3, min(base - body.y - small.line_height - 2, (x1 - x0) // 4))
    total = (st.flown_km or 0) + (st.left_km or 0)
    f = (st.flown_km or 0) / total if total else 0.0
    if st.phase == "landed":
        f = 1.0
    for i in range(x1 - x0 + 1):
        t = i / max(1, x1 - x0)
        y = round(base - 4 * height * t * (1 - t))
        canvas.pixel(x0 + i, y, ROUTE if t <= f else (FAINT if i % 2 else LABEL))
    px, py = round(x0 + (x1 - x0) * f), round(base - 4 * height * f * (1 - f))
    canvas.rect(px - 1, py - 1, 3, 3, TEXT, filled=True)
