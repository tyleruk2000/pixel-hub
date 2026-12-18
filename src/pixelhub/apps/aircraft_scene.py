"""The aircraft app's ``sky`` view: the aircraft overhead against the real sky at home.

Atmosphere rather than illustration: a multi-stop gradient from the sun's elevation
(day haze, golden hour, twilight bands, night), a sparse star field at night, a
small moon in its true phase, a low distant ridge, and soft cloud layers only when
the nearest airport's METAR reports cloud (no other request is made).

The aircraft are PixelHub's side elevations (``aircraft_profiles``), drawn at a
common scale from their real lengths, level or pitched by their actual climb
angle (a few degrees at most), and placed by altitude: the higher one higher in
the frame. Each has a small caption on a hairline leader; the subject is named in
the caption band below. Paper gets the same scene as a hairline drawing.
Backdrops and drawings are cached between frames.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

from PIL import Image, ImageDraw, ImageFilter

from pixelhub.apps.aircraft_cards import identity
from pixelhub.apps.aircraft_hires import Scene, altitude, altitude_unit, distance, livery
from pixelhub.apps.aircraft_profiles import Profile, profile_for, render
from pixelhub.apps.astronomy import moon_now, solar_elevation
from pixelhub.providers.aircraft_types import type_name
from pixelhub.providers.geo import compass_point
from pixelhub.render import Align, Canvas
from pixelhub.sdk.charts import compass_rose
from pixelhub.sdk.data import DataState, format_age
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, draw_text, width_of
from pixelhub.sdk.icons import moon_outline
from pixelhub.sdk.page import updated_text
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pattern, Pen, mix, vertical_gradient

if TYPE_CHECKING:
    from pixelhub.apps.aircraft_sky import Sighting
    from pixelhub.render import RGB

# (sun elevation, zenith, mid sky, horizon), interpolated between neighbours
SKY_KEYS: tuple[tuple[float, RGB, RGB, RGB], ...] = (
    (-18.0, (2, 3, 8), (5, 7, 16), (10, 13, 26)),
    (-10.0, (5, 8, 20), (12, 17, 38), (34, 36, 62)),
    (-5.0, (12, 20, 48), (40, 52, 92), (122, 98, 112)),
    (-1.0, (24, 40, 80), (78, 92, 130), (206, 140, 104)),
    (4.0, (40, 70, 124), (104, 136, 176), (222, 186, 150)),
    (15.0, (46, 92, 156), (112, 156, 204), (200, 214, 226)),
    (45.0, (40, 92, 164), (100, 152, 210), (190, 210, 228)),
)
COVER_LAYERS = {"FEW": 1, "SCT": 2, "BKN": 3, "OVC": 4, "OVX": 4}
DIM_EMISSIVE = 0.62
"""OLED/AMOLED: the sky is drawn this bright, to spare the panel."""
CAPTION: RGB = (236, 238, 242)
REFERENCE_M = 40.0
"""An aircraft this long fills ``SPAN`` of the frame width."""
SPAN = 0.34
MAX_PITCH = 6.0
BRIGHT_STARS = 0.97
"""Share of stars (above this hash) drawn a touch larger."""


def sky_colours(elevation: float) -> tuple[RGB, RGB, RGB]:
    if elevation <= SKY_KEYS[0][0]:
        return SKY_KEYS[0][1:]
    for (e0, *c0), (e1, *c1) in itertools.pairwise(SKY_KEYS):
        if elevation <= e1:
            f = (elevation - e0) / (e1 - e0)
            return mix(c0[0], c1[0], f), mix(c0[1], c1[1], f), mix(c0[2], c1[2], f)
    return SKY_KEYS[-1][1:]


Disc = tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class Backdrop:
    width: int
    height: int
    paper: bool
    elevation: int
    """Sun elevation, rounded to 2 degrees (the cache key)."""
    moon_lit: int
    """Moon illumination in tenths, negative while waning; 0 hides it."""
    layers: int
    """Cloud layers from the METAR cover."""
    dim: bool
    ground: int
    """The horizon (pixels from the top): just above the caption."""

    @property
    def disc(self) -> Disc | None:
        """Visible sun or moon, as a centre and radius in screen pixels."""
        radius = min(self.width, self.height) * 0.024
        if self.elevation > -2:  # noqa: PLR2004
            high = self.elevation > 25  # noqa: PLR2004
            x = self.width * (0.12 if high else 0.88)
            y = self.ground * (
                0.18 if high else (0.94 - 0.7 * max(0.0, min(1.0, self.elevation / 25)))
            )
            return x, y, radius
        return (self.width * 0.12, self.ground * 0.2, radius * 0.8) if self.moon_lit else None


def _hash(i: int, salt: int) -> float:
    """A stable pseudo-random number in [0, 1): no randomness at runtime."""
    x = math.sin(i * 12.9898 + salt * 78.233) * 43758.5453
    return x - math.floor(x)


def ridge(width: int, ground: int, rise: float) -> list[tuple[float, float]]:
    """A low, distant ridge line standing on ``ground``."""
    pts = []
    for i in range(121):
        t = i / 120
        wave = (
            0.5
            + 0.28 * math.sin(t * 2 * math.pi * 1.15 + 0.6)
            + 0.16 * math.sin(t * 2 * math.pi * 3.3 + 1.7)
        )
        pts.append((width * t, ground - rise * wave))
    return pts


@lru_cache(maxsize=8)
def backdrop(b: Backdrop) -> Image.Image:
    style = Style.paper() if b.paper else Style.colour()
    canvas = Canvas(b.width, b.height, style.background)
    zenith, mid, low = sky_colours(b.elevation)
    if b.dim:
        zenith, mid, low = (mix((0, 0, 0), c, DIM_EMISSIVE) for c in (zenith, mid, low))
    if not b.paper:
        vertical_gradient(
            canvas, Rect(0, 0, b.width, b.ground), [(0.0, zenith), (0.55, mid), (1.0, low)]
        )
        vertical_gradient(
            canvas,
            Rect(0, b.ground, b.width, b.height - b.ground),
            [(0.0, mix(low, (0, 0, 0), 0.75)), (1.0, (0, 0, 0))],
        )
        if b.elevation < -8:  # noqa: PLR2004
            _stars(canvas, b, zenith)
        if b.layers:
            _clouds(canvas, b, (zenith, mid, low))
    rise = min(b.width, b.height) * 0.035
    with Pen(canvas, style) as pen:
        _sun_or_moon(pen, b, style)
        line = ridge(b.width, b.ground, rise)
        if b.paper:
            pen.line([(0, b.ground), (b.width, b.ground)], style.text, 1)
            pen.line(line, style.text, 1)
        else:
            pen.polygon(
                [(0.0, float(b.ground + 1)), *line, (float(b.width), float(b.ground + 1))],
                fill=mix(low, (0, 0, 0), 0.68),
            )
    return canvas.image


def _stars(canvas: Canvas, b: Backdrop, zenith: RGB) -> None:
    """A sparse, quiet star field: small points, varied brightness, fading near the horizon."""
    fade = min(1.0, (-8 - b.elevation) / 8)
    count = int(b.width * b.ground / 5200)
    for i in range(count):
        x, y = int(_hash(i, 1) * b.width), int(_hash(i, 2) ** 1.4 * b.ground * 0.85)
        level = (0.25 + 0.6 * _hash(i, 4) ** 3) * fade * (1 - y / b.ground * 0.6)
        canvas.pixel(x, y, mix(zenith, (232, 236, 255), level))
        if _hash(i, 5) > BRIGHT_STARS:  # a few brighter ones, a touch larger
            for dx, dy in ((1, 0), (0, 1)):
                canvas.pixel(x + dx, y + dy, mix(zenith, (232, 236, 255), level * 0.45))


def _clouds(canvas: Canvas, b: Backdrop, sky: tuple[RGB, RGB, RGB]) -> None:
    """Soft, low-contrast strata (one per reported layer)."""
    zenith, mid, low = sky
    day = b.elevation > 0
    layer = Image.new("L", (b.width, b.height))
    draw = ImageDraw.Draw(layer)
    for k in range(b.layers * 3):
        cx = _hash(k, 7) * b.width
        cy = b.ground * (0.3 + 0.5 * _hash(k, 8))
        w = b.width * (0.25 + 0.3 * _hash(k, 9))
        h = b.ground * (0.025 + 0.03 * _hash(k, 10))
        draw.ellipse(
            (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), fill=int(90 + 70 * _hash(k, 11))
        )
    layer = layer.filter(ImageFilter.GaussianBlur(max(2.0, b.height / 40)))
    tone = mix(low, (255, 255, 255), 0.35) if day else mix(mid, zenith, 0.4)
    canvas.image.paste(tone, (0, 0), layer.point(lambda v: v * 0.55))


def _glow(
    pen: Pen, centre: tuple[float, float], radius: float, colour: RGB, strength: float
) -> None:
    """A soft radial glow (a blurred disc), on the pen's own supersampled image."""
    mask = Image.new("L", pen.image.size)
    x, y = pen.xy(*centre)
    rr = radius * pen.ss / 2
    ImageDraw.Draw(mask).ellipse((x - rr, y - rr, x + rr, y + rr), fill=round(255 * strength))
    mask = mask.filter(ImageFilter.GaussianBlur(rr * 0.7))
    pen.image.paste(colour, (0, 0), mask)


def _sun_or_moon(pen: Pen, b: Backdrop, style: Style) -> None:
    disc = b.disc
    if disc is None:
        return
    x, y, r = disc
    if b.elevation > -2:  # noqa: PLR2004
        if b.paper:
            pen.circle(x, y, r, outline=style.text, width=1)
            return
        core = mix((255, 206, 140), (255, 250, 236), max(0.0, min(1.0, b.elevation / 20)))
        _glow(pen, (x, y), r * 4.5, core, 0.28)
        pen.circle(x, y, r, fill=core)
    else:
        rr = r
        lit = abs(b.moon_lit) / 10
        shape = moon_outline((x, y), rr, lit, waxing=b.moon_lit > 0)
        if b.paper:
            pen.circle(x, y, rr, fill=style.text, pattern=Pattern.DOTS)
            pen.polygon(shape, fill=style.background)
            pen.circle(x, y, rr, outline=style.text, width=1)
            return
        zenith = sky_colours(b.elevation)[0]
        _glow(pen, (x, y), rr * 5, (200, 204, 214), 0.12)
        pen.circle(x, y, rr, fill=mix(zenith, (220, 222, 210), 0.1))
        pen.polygon(shape, fill=(224, 224, 212))


# -- the aircraft --------------------------------------------------------------------------------


def pitch(s: Sighting) -> float:
    """The climb or descent angle (degrees) from vertical rate and ground speed."""
    a = s.aircraft
    if not a.vertical_rate_fpm or not a.ground_speed_kt:
        return 0.0
    angle = math.degrees(math.atan2(a.vertical_rate_fpm, a.ground_speed_kt * 101.27))
    return max(-MAX_PITCH, min(MAX_PITCH, angle))


@dataclass(frozen=True, slots=True)
class Placed:
    s: Sighting
    image: Image.Image
    x: int
    y: int

    @property
    def box(self) -> Rect:
        return Rect(self.x, self.y, self.image.width, self.image.height)


def _drawing(s: Sighting, length: int, *, paper: bool) -> Image.Image:
    p: Profile = profile_for(s.aircraft)
    track = s.aircraft.track_deg
    right = track is None or track < 180  # noqa: PLR2004
    image = render(p, length, livery(s), paper=paper, facing_right=right)
    angle = pitch(s)
    if abs(angle) >= 0.5 and not paper:  # noqa: PLR2004
        image = image.rotate(
            angle if right else -angle, resample=Image.Resampling.BICUBIC, expand=True
        )
    return image


def place(canvas: Canvas, scene: Scene, art: Rect, sightings: list[Sighting]) -> list[Placed]:
    """Common scale from real lengths; the second one farther (smaller); higher altitude
    higher in the frame; never overlapping."""
    m = Metrics.of(canvas.width, canvas.height)
    ppm = art.width * (SPAN if not m.tall else 0.78) / REFERENCE_M
    out: list[Placed] = []
    alts = [s.aircraft.altitude_ft or 0 for s in sightings]
    for i, s in enumerate(sightings):
        p = profile_for(s.aircraft)
        k = 1.0 if i == 0 else 0.55
        length = round(
            max(
                art.width * 0.07,
                min(art.width * (0.62 if not m.tall else 0.85), p.length_m * ppm * k),
            )
        )
        image = _drawing(s, length, paper=scene.style.eink)
        if len(sightings) == 1:
            level = 0.55
        else:
            higher = alts[i] >= alts[1 - i]
            level = 0.3 if higher else 0.68
            if alts[0] == alts[1]:
                level = 0.62 if i == 0 else 0.28
        cy = art.y + round(art.height * level)
        if m.tall:
            cx = art.x + art.width // 2
        else:
            cx = art.x + round(art.width * (0.36 if i == 0 else 0.74))
        x, y = cx - image.width // 2, cy - image.height // 2
        x = max(art.x + m.margin, min(art.right - m.margin - image.width, x))
        y = max(art.y + m.margin * 2, min(art.bottom - image.height - m.gap, y))
        placed = Placed(s, image, x, y)
        if i and any(_overlap(placed.box, o.box, m.gap * 2) for o in out):
            continue
        out.append(placed)
    return out


def _overlap(a: Rect, b: Rect, gap: int) -> bool:
    return (
        a.x < b.right + gap
        and b.x < a.right + gap
        and a.y < b.bottom + gap
        and b.y < a.bottom + gap
    )


def _caption_for(scene: Scene, s: Sighting) -> str:
    alt = altitude(s, scene.units)
    unit = f" {altitude_unit(scene.units)}" if alt and alt != "Ground" else ""
    return f"{s.label} · {alt or '--'}{unit}"


def clear_disc(label: Rect, bounds: Rect, disc: Disc | None, *, gap: int) -> int:
    """Shift a caption to the nearest free side of the sun or moon."""
    if disc is None:
        return label.x
    x, y, r = disc
    pad = r + gap
    if (
        label.bottom <= y - pad
        or label.y >= y + pad
        or label.right <= x - pad
        or label.x >= x + pad
    ):
        return label.x
    left = math.floor(x - pad) - label.width
    right = math.ceil(x + pad)
    choices = (v for v in (left, right) if bounds.x <= v <= bounds.right - label.width)
    return min(choices, key=lambda v: abs(v - label.x), default=label.x)


def _leader(canvas: Canvas, scene: Scene, placed: Placed, art: Rect, disc: Disc | None) -> None:
    """A small caption beside the drawing, joined to it by a hairline leader."""
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    size = m.label_for(style) if style.eink else m.small
    text = _caption_for(scene, placed.s)
    w = width_of(text, size, "semibold")
    box = placed.box
    above = box.y - m.gap * 2 - cap(size) > art.y + m.margin * 2
    if not above and box.bottom + m.gap * 2 + cap(size) > art.bottom - m.gap:
        above = box.y - m.gap * 2 - cap(size) > art.y  # no room below: a tall drawing
    anchor = (box.x + box.width * 0.62, box.y + box.height * (0.5 if above else 0.75))
    tx = int(min(art.right - m.margin - w, max(art.x + m.margin, anchor[0] + m.gap)))
    ty = int(box.y - m.gap * 2) if above else int(box.bottom + m.gap * 2 + cap(size))
    tx = clear_disc(
        Rect(tx, ty - cap(size), w, cap(size) + 3), art.inset(m.margin, 0), disc, gap=m.gap
    )
    ink = style.text if style.eink else CAPTION
    with Pen(canvas, style, Rect(art.x, art.y, art.width, art.height)) as pen:
        end: tuple[float, float]
        if anchor[0] < tx - 3:
            end = (tx - 3, ty - cap(size) // 2)
        elif anchor[0] > tx + w + 3:
            end = (tx + w + 3, ty - cap(size) // 2)
        else:  # the text sits over the anchor: the leader stops just short of it
            end = (anchor[0], ty + 4 if above else ty - cap(size) - 4)
        pen.line(
            [anchor, (anchor[0] + (end[0] - anchor[0]) * 0.4, end[1]), end],
            mix(ink, (0, 0, 0), 0.25) if not style.eink else ink,
            1,
        )
        pen.dot(*anchor, 1.6, ink)
    draw_text(canvas, style, tx, ty, text, size=size, color=ink, weight="semibold")


# -- the page ------------------------------------------------------------------------------------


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
    caption_h = round(m.em * 4.2) if not m.tall else round(m.em * 5.4)
    key = Backdrop(
        canvas.width,
        canvas.height,
        style.eink,
        round(elevation / 2) * 2,
        lit,
        COVER_LAYERS.get(cover or "", 0),
        dim,
        canvas.height - caption_h,
    )
    canvas.image.paste(backdrop(key))
    subject = scene.subject
    if subject is None:
        return
    art = Rect(
        0,
        0,
        canvas.width,
        canvas.height - caption_h - round(min(canvas.width, canvas.height) * 0.02),
    )
    others = [s for s in scene.shown if s is not subject][:1]
    placed = place(canvas, scene, art, [subject, *others])
    for p in reversed(placed):
        canvas.image.paste(p.image, (p.x, p.y), p.image)
    for p in placed:
        _leader(canvas, scene, p, art, key.disc)
    _caption(canvas, scene, subject, Rect(0, canvas.height - caption_h, canvas.width, caption_h))
    _corner(canvas, scene)


def _caption(canvas: Canvas, scene: Scene, s: Sighting, rect: Rect) -> None:
    """Airline first, then the technical line: flight · route · type · altitude · where."""
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    if style.eink:
        canvas.rect(rect.x, rect.y, rect.width, rect.height, style.background, filled=True)
        canvas.hline(rect.x, rect.y, rect.width, style.text)
    else:
        canvas.rect(rect.x, rect.y, rect.width, rect.height, (0, 0, 0), filled=True)
        canvas.hline(rect.x, rect.y, rect.width, style.border)
    inner = rect.inset(m.margin, m.gap + m.gap // 2)
    r = min(inner.height / 2 - 1, m.em * 1.4)
    compass_rose(
        canvas,
        style,
        inner.right - r,
        inner.y + inner.height / 2,
        r,
        direction_from=s.bearing + 180,
        color=style.signal((255, 176, 0)),
        labels=False,
    )
    text_w = round(inner.width - 2 * r - m.gap * 3)
    big = round(m.em * 1.3)
    y = inner.y + cap(big)
    who = identity(s).title() if s.airline else s.label
    draw_fitted(canvas, style, inner.x, y, who, width=text_w, size=big, weight="semibold")
    route = s.route
    alt = altitude(s, scene.units)
    parts = [
        s.label if s.airline else None,
        f"{route.origin.code} → {route.destination.code}" if route else None,
        type_name(s.aircraft.type_code),
        f"{alt} {altitude_unit(scene.units)}" if alt and alt != "Ground" else alt,
        f"{distance(s.distance_km, scene.units, coarse=scene.coarse)} {compass_point(s.bearing)}",
    ]
    line = "  ·  ".join(p for p in parts if p)
    size = m.label_for(style) if style.eink else round(m.em * 0.85)
    y += m.gap + cap(size) + m.gap // 2
    draw_fitted(
        canvas,
        style,
        inner.x,
        y,
        line,
        width=text_w,
        size=size,
        color=style.muted if not style.eink else style.text,
    )


def _corner(canvas: Canvas, scene: Scene) -> None:
    """Updated stamp and data markers, small, in the top right (paper keeps its last image)."""
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    size = m.label_for(style) if style.eink else m.small
    parts = [updated_text(scene.fetched_at or scene.ctx.now, scene.ctx)]
    data = scene.data
    if data.state is DataState.STALE and data.age is not None:
        parts.append(f"STALE {format_age(data.age)}")
    if data.simulated:
        parts.append("SIM")
    text = "  ·  ".join(parts)
    x, y = canvas.width - m.margin, m.margin + cap(size)
    w = width_of(text, size, "semibold")
    pad = max(3, size // 3)
    box = Rect(x - w - pad, y - cap(size) - pad, w + 2 * pad, cap(size) + 2 * pad)
    if style.eink:
        canvas.rect(box.x, box.y, box.width, box.height, style.background, filled=True)
        ink = style.text
    else:
        with Pen(canvas, style, box.inset(-1, -1)) as pen:
            pen.rect(box, fill=(0, 0, 0), radius=pad)
        stale = data.state is DataState.STALE
        ink = style.caution if stale else (style.sim if data.simulated else CAPTION)
    draw_text(canvas, style, x, y, text, size=size, color=ink, weight="semibold", align=Align.RIGHT)
