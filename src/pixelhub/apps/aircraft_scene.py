"""The aircraft app's ``sky`` view: an illustrated sky with the aircraft overhead.

The backdrop follows the real sky at home: its colour from the sun's elevation
(day, golden hour, dusk, night with stars and the moon in its phase), clouds only
when the nearest airport's METAR reports them (the app's idle METAR option; no
other request is made). One or two aircraft are drawn as PixelHub's own generic
side profiles by type family, tinted with the airline's accent swatch, facing the
way they fly, with captions and a small compass for where to look.

Paper gets the same scene as line art: a white sky, hatched hills and clouds.
Backdrops and sprites are cached between frames.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

from PIL import Image

from pixelhub.apps.aircraft_cards import identity
from pixelhub.apps.aircraft_hires import Scene, altitude, altitude_unit, distance, place_name
from pixelhub.apps.aircraft_profiles import ASPECT, family_for, sprite
from pixelhub.apps.aircraft_status import accent
from pixelhub.apps.astronomy import moon_now, solar_elevation
from pixelhub.providers.aircraft_types import type_name
from pixelhub.providers.geo import compass_point
from pixelhub.render import Align, Canvas
from pixelhub.sdk.charts import compass_rose
from pixelhub.sdk.data import DataState, format_age
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, draw_text, width_of
from pixelhub.sdk.icons import moon_outline
from pixelhub.sdk.page import chip, updated_text
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pattern, Pen, mix, vertical_gradient

if TYPE_CHECKING:
    from pixelhub.apps.aircraft_sky import Sighting
    from pixelhub.render import RGB

# (sun elevation, zenith colour, horizon colour), interpolated between neighbours
SKY_KEYS: tuple[tuple[float, RGB, RGB], ...] = (
    (-18.0, (3, 5, 14), (14, 18, 38)),
    (-9.0, (10, 14, 40), (58, 52, 96)),
    (-3.0, (28, 38, 88), (214, 116, 92)),
    (3.0, (54, 92, 160), (246, 176, 112)),
    (12.0, (44, 104, 190), (150, 196, 236)),
    (40.0, (32, 98, 196), (128, 186, 238)),
)
COVER_PUFFS = {"FEW": 1, "SCT": 2, "BKN": 4, "OVC": 6, "OVX": 6}
DIM_EMISSIVE = 0.62
"""OLED/AMOLED: the sky is drawn this bright, to spare the panel."""


def sky_colours(elevation: float) -> tuple[RGB, RGB]:
    if elevation <= SKY_KEYS[0][0]:
        return SKY_KEYS[0][1], SKY_KEYS[0][2]
    for (e0, z0, h0), (e1, z1, h1) in itertools.pairwise(SKY_KEYS):
        if elevation <= e1:
            f = (elevation - e0) / (e1 - e0)
            return mix(z0, z1, f), mix(h0, h1, f)
    return SKY_KEYS[-1][1], SKY_KEYS[-1][2]


@dataclass(frozen=True, slots=True)
class Backdrop:
    width: int
    height: int
    paper: bool
    elevation: int
    """Sun elevation, rounded to 2 degrees (the cache key)."""
    moon_lit: int
    """Moon illumination in tenths, negative while waning; 0 hides it."""
    puffs: int
    dim: bool
    ground: int
    """Where the hills stand (pixels from the top): just above the caption."""


def _hash(i: int, salt: int) -> float:
    """A stable pseudo-random number in [0, 1) (stars, hills): no randomness at runtime."""
    x = math.sin(i * 12.9898 + salt * 78.233) * 43758.5453
    return x - math.floor(x)


def horizon(width: int, height: int, ground: int) -> list[tuple[float, float]]:
    """A gentle line of distant hills standing on ``ground``."""
    rise = min(width, height) * 0.07
    pts = []
    for i in range(81):
        t = i / 80
        wave = (
            0.55
            + 0.3 * math.sin(t * 2 * math.pi * 1.3 + 1.0)
            + 0.15 * math.sin(t * 2 * math.pi * 3.7)
        )
        pts.append((width * t, ground - rise * wave))
    return [(0.0, float(height)), *pts, (float(width), float(height))]


@lru_cache(maxsize=8)
def backdrop(b: Backdrop) -> Image.Image:
    canvas = Canvas(b.width, b.height, (255, 255, 255))
    style = Style.paper() if b.paper else Style.colour()
    zenith, low = sky_colours(b.elevation)
    if b.dim:
        zenith, low = mix((0, 0, 0), zenith, DIM_EMISSIVE), mix((0, 0, 0), low, DIM_EMISSIVE)
    if not b.paper:
        vertical_gradient(
            canvas, Rect(0, 0, b.width, b.height), [(0.0, zenith), (0.85, low), (1.0, low)]
        )
    night = b.elevation < -8  # noqa: PLR2004
    with Pen(canvas, style) as pen:
        if night and not b.paper:
            for i in range(int(b.width * b.height / 2600)):
                x, y = _hash(i, 1) * b.width, _hash(i, 2) * b.height * 0.75
                pen.dot(
                    x,
                    y,
                    0.6 + _hash(i, 3) * 0.9,
                    mix(zenith, (235, 238, 255), 0.35 + _hash(i, 4) * 0.5),
                )
        _sun_or_moon(pen, b, style)
        for k in range(b.puffs):
            _cloud(pen, b, style, k)
        hills = horizon(b.width, b.height, b.ground)
        if b.paper:
            pen.polygon(hills, fill=style.text, pattern=Pattern.DIAGONAL)
            pen.line(hills[1:-1], style.text, 2)
        else:
            pen.polygon(hills, fill=mix(low, (0, 0, 0), 0.62))
    return canvas.image


def _sun_or_moon(pen: Pen, b: Backdrop, style: Style) -> None:
    """The sun by its elevation (right while low, top left when high), or the moon in its
    phase at the top left; both keep clear of where the aircraft go."""
    r = min(b.width, b.height) * 0.06
    if b.elevation > -4:  # noqa: PLR2004
        high = b.elevation > 25  # noqa: PLR2004
        x = b.width * (0.13 if high else 0.9)
        y = b.ground * (0.2 if high else (0.9 - 0.75 * max(0.0, min(1.0, b.elevation / 25))))
        if b.paper:
            pen.circle(x, y, r, outline=style.text, width=2)
            for deg in range(0, 360, 30):
                a = math.radians(deg)
                pen.line(
                    [
                        (x + r * 1.35 * math.sin(a), y - r * 1.35 * math.cos(a)),
                        (x + r * 1.75 * math.sin(a), y - r * 1.75 * math.cos(a)),
                    ],
                    style.text,
                    2,
                )
        else:
            glow = mix((255, 214, 120), (255, 255, 240), max(0.0, min(1.0, b.elevation / 20)))
            around = mix(*sky_colours(b.elevation), y / b.height)
            for k, f in ((2.4, 0.08), (1.8, 0.14), (1.35, 0.25)):
                pen.circle(x, y, r * k, fill=mix(around, glow, f))
            pen.circle(x, y, r, fill=glow)
    elif b.moon_lit:
        _moon(pen, b, style, (b.width * 0.13, b.ground * 0.2), r * 0.85)


def _moon(pen: Pen, b: Backdrop, style: Style, centre: tuple[float, float], r: float) -> None:
    x, y = centre
    lit = abs(b.moon_lit) / 10
    shape = moon_outline((x, y), r, lit, waxing=b.moon_lit > 0)
    if b.paper:
        pen.circle(x, y, r, fill=style.text, pattern=Pattern.DOTS)
        pen.polygon(shape, fill=style.background)
        pen.circle(x, y, r, outline=style.text, width=2)
        return
    zenith = sky_colours(b.elevation)[0]
    pen.circle(x, y, r, fill=mix(zenith, (226, 226, 206), 0.12))
    pen.polygon(shape, fill=(226, 226, 206))


def _cloud(pen: Pen, b: Backdrop, style: Style, k: int) -> None:
    cx = b.width * (0.12 + 0.76 * _hash(k, 7))
    cy = b.height * (0.18 + 0.45 * _hash(k, 8))
    s = min(b.width, b.height) * (0.08 + 0.05 * _hash(k, 9))
    puffs = ((-1.2, 0.2, 0.7), (-0.4, -0.2, 1.0), (0.5, 0.0, 0.85), (1.3, 0.25, 0.6))
    zenith, low = sky_colours(b.elevation)
    tone = mix(low, (255, 255, 255), 0.5) if not b.paper else style.text
    for dx, dy, rr in puffs:
        if b.paper:
            pen.circle(
                cx + dx * s,
                cy + dy * s,
                rr * s,
                fill=style.background,
                outline=style.text,
                width=1.5,
            )
        else:
            pen.circle(
                cx + dx * s, cy + dy * s, rr * s, fill=mix(tone, zenith, 0.25 if b.dim else 0.05)
            )
    if b.paper:
        for dx, dy, rr in puffs:
            pen.circle(cx + dx * s, cy + dy * s, rr * s - 1.5, fill=style.background)
        pen.rect(
            Rect(round(cx - 1.6 * s), round(cy + 0.1 * s), round(3.2 * s), round(0.75 * s)),
            fill=style.background,
        )
        pen.line([(cx - 1.75 * s, cy + 0.85 * s), (cx + 1.85 * s, cy + 0.85 * s)], style.text, 1.5)


def draw_sky(canvas: Canvas, scene: Scene) -> None:
    style, ctx = scene.style, scene.ctx
    m = Metrics.of(canvas.width, canvas.height)
    lat, lon = scene.home
    elevation = solar_elevation(ctx.now, lat, lon)
    moon = moon_now(ctx.now)
    lit = round(moon.illumination * 10) * (1 if moon.waxing else -1)
    caps = ctx.capabilities
    dim = caps is not None and caps.technology in {"oled", "amoled"}
    cover = scene.metar.cover if scene.metar is not None else None
    caption_h = round(m.em * 5.6) if not m.tall else round(m.em * 6.4)
    key = Backdrop(
        canvas.width,
        canvas.height,
        style.eink,
        round(elevation / 2) * 2,
        lit,
        COVER_PUFFS.get(cover or "", 0),
        dim,
        canvas.height - caption_h,
    )
    canvas.image.paste(backdrop(key))
    art = Rect(0, 0, canvas.width, canvas.height - caption_h)
    subject = scene.subject
    if subject is None:
        return
    haze = mix(*sky_colours(key.elevation), 0.3)
    main = _place(canvas, scene, subject, art, None)
    others = [s for s in scene.shown if s is not subject][:1]
    if others:
        far = _place(canvas, scene, others[0], art, main)
        if far is not None:
            _paste(canvas, scene, others[0], far, haze)
    if main is not None:
        _paste(canvas, scene, subject, main, None)
    _caption(canvas, scene, subject, Rect(0, canvas.height - caption_h, canvas.width, caption_h))
    _corner(canvas, scene)


@dataclass(frozen=True, slots=True)
class Placed:
    image: Image.Image
    x: int
    y: int

    @property
    def box(self) -> Rect:
        return Rect(self.x, self.y, self.image.width, self.image.height)


def _place(
    canvas: Canvas, scene: Scene, s: Sighting, art: Rect, main: Placed | None
) -> Placed | None:
    """Size and position a sprite: the subject large and low, a second one smaller and
    higher beside it (skipped when there is no room for it)."""
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    primary = main is None
    share = (0.56 if primary else 0.3) if not m.tall else (0.9 if primary else 0.5)
    width = round(min(art.width * share, art.height * (0.7 if primary else 0.36) / ASPECT))
    track = s.aircraft.track_deg
    right = track is None or track < 180  # noqa: PLR2004
    image = sprite(family_for(s.aircraft), width, accent(s), paper=style.eink, facing_right=right)
    rate = s.aircraft.vertical_rate_fpm or 0
    pitch = max(-5.0, min(5.0, rate / 400))
    if abs(pitch) >= 1 and not style.eink:
        image = image.rotate(
            pitch if right else -pitch, resample=Image.Resampling.BICUBIC, expand=True
        )
    if main is None:
        if m.tall:
            x = art.x + (art.width - image.width) // 2
            y = art.y + round(art.height * 0.62) - image.height // 2
        else:
            x = art.x + round(art.width * 0.05)
            y = art.y + round(art.height * 0.58) - image.height // 2
        return Placed(image, x, y)
    if m.tall:
        x = art.x + (art.width - image.width) // 2
        y = art.y + round(art.height * 0.14)
        fits = y + image.height + m.em * 2 < main.y
    else:
        x = max(
            main.x + main.image.width + m.gap * 2, art.x + art.width * 2 // 3 - image.width // 2
        )
        y = art.y + round(art.height * 0.16)
        fits = x + image.width <= art.right - m.margin
    return Placed(image, x, y) if fits else None


def _paste(canvas: Canvas, scene: Scene, s: Sighting, placed: Placed, haze: RGB | None) -> None:
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    image = placed.image
    if haze is not None and not style.eink:  # farther away: a little hazier
        veil = Image.new("RGBA", image.size, (*haze, 0))
        veil.putalpha(image.getchannel("A").point(lambda v: v * 0.35))
        image = Image.alpha_composite(image, veil)
    canvas.image.paste(image, (placed.x, placed.y), image)
    if haze is not None:
        size = m.label_for(style) if style.eink else m.small
        alt = altitude(s, scene.units)
        unit = f" {altitude_unit(scene.units)}" if alt and alt != "Ground" else ""
        text = f"{s.label} · {alt or '--'}{unit}"
        _label_box(
            canvas,
            style,
            (placed.x + image.width // 2, placed.y + image.height + m.gap + cap(size)),
            text,
            size=size,
        )


def _label_box(canvas: Canvas, style: Style, at: tuple[int, int], text: str, *, size: int) -> None:
    cx, baseline = at
    w = width_of(text, size, "semibold")
    pad = max(3, size // 3)
    box = Rect(cx - w // 2 - pad, baseline - cap(size) - pad, w + 2 * pad, cap(size) + 2 * pad)
    if style.eink:
        canvas.rect(box.x, box.y, box.width, box.height, style.background, filled=True)
        canvas.rect(box.x, box.y, box.width, box.height, style.text)
        ink = style.text
    else:
        with Pen(canvas, style, box.inset(-1, -1)) as pen:
            pen.rect(box, fill=(0, 0, 0), radius=pad)
        ink = (236, 238, 242)
    draw_text(
        canvas,
        style,
        cx,
        baseline,
        text,
        size=size,
        color=ink,
        weight="semibold",
        align=Align.CENTER,
    )


def _caption(canvas: Canvas, scene: Scene, s: Sighting, rect: Rect) -> None:
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    if style.eink:
        canvas.rect(rect.x, rect.y, rect.width, rect.height, style.background, filled=True)
        canvas.rect(rect.x, rect.y, rect.width, 2, style.text, filled=True)
    else:
        canvas.rect(rect.x, rect.y, rect.width, rect.height, (0, 0, 0), filled=True)
        canvas.hline(rect.x, rect.y, rect.width, style.border)
    inner = rect.inset(m.margin, m.gap)
    r = min(inner.height / 2 - 2, m.em * 1.9)
    compass_x = inner.right - r
    compass_rose(
        canvas,
        style,
        compass_x,
        inner.y + inner.height / 2,
        r,
        direction_from=s.bearing + 180,
        color=style.signal(accent(s)),
        labels=False,
    )
    text_w = round(inner.width - 2 * r - m.gap * 2)
    big = round(m.em * 1.45)
    y = inner.y + cap(big)
    who = identity(s).title() if s.airline else s.label
    route = s.route
    head = f"{who}  {route.origin.code} → {route.destination.code}" if route is not None else who
    draw_fitted(canvas, style, inner.x, y, head, width=text_w, size=big, weight="semibold")
    alt = altitude(s, scene.units)
    facts = [
        type_name(s.aircraft.type_code),
        f"{alt} {altitude_unit(scene.units)}" if alt and alt != "Ground" else alt,
        f"{distance(s.distance_km, scene.units, coarse=scene.coarse)} {compass_point(s.bearing)}",
    ]
    if s.airline and route is None:
        facts.insert(0, s.label)
    line = "  ·  ".join(f for f in facts if f)
    lines = [line]
    if route is not None:
        cities = (
            place_name(route.origin.city or route.origin.code),
            place_name(route.destination.city or route.destination.code),
        )
        lines.insert(
            0,
            f"{s.label}  {cities[0]} to {cities[1]}"
            if s.airline
            else f"{cities[0]} to {cities[1]}",
        )
    size = m.em if not style.eink else max(m.label_for(style), m.em - 2)
    for text in lines:
        y += m.gap + cap(size) + (m.gap // 2 if text is lines[0] else 0)
        if y > rect.bottom - m.gap // 2:
            break
        draw_fitted(
            canvas,
            style,
            inner.x,
            y,
            text,
            width=text_w,
            size=size,
            color=style.muted if not style.eink else style.text,
        )


def _corner(canvas: Canvas, scene: Scene) -> None:
    """Updated stamp and data markers in the top corner (paper keeps its last image)."""
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    size = m.label_for(style) if style.eink else m.small
    stamp = updated_text(scene.fetched_at or scene.ctx.now, scene.ctx)
    data = scene.data
    right = canvas.width - m.margin
    baseline = m.margin + cap(size)
    if data.simulated:
        right = (
            chip(
                canvas,
                style,
                right,
                baseline,
                "SIM",
                size=size,
                tone=style.sim if not style.eink else style.text,
                solid=True,
            )
            - m.gap // 2
        )
    if data.state is DataState.STALE and data.age is not None:
        right = (
            chip(
                canvas,
                style,
                right,
                baseline,
                f"STALE {format_age(data.age)}",
                size=size,
                tone=style.caution,
                solid=True,
            )
            - m.gap // 2
        )
    x = right - width_of(stamp, size, "semibold") // 2 - max(3, size // 3)
    _label_box(canvas, style, (x, baseline), stamp, size=size)
