"""Side-elevation geometry of fixed-wing transports, in metres.

x runs from the tail (0) to the nose (the overall length); y is down from the
fuselage centre line. Everything derives from a ``Series`` (published
dimensions) and the type's length: the fuselage tube with its nose and upswept
tail cone, and the lifting surfaces in a shallow three-quarter projection. A
swept wing with dihedral projects as a long shallow blade: the root chord low on
the body, the leading edge running aft and gently up to a tip well behind it.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pixelhub.apps.aircraft_profiles.catalog import Profile

Pt = tuple[float, float]
KINK = 0.33
"""Where the trailing edge of a jet wing cranks, as a share of the exposed span."""


def bezier(p0: Pt, p1: Pt, p2: Pt, p3: Pt, n: int = 14) -> list[Pt]:
    """A cubic Bezier curve sampled at ``n`` + 1 points."""
    out = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        a, b, c, d = u**3, 3 * u * u * t, 3 * u * t * t, t**3
        out.append(
            (
                a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
                a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1],
            )
        )
    return out


def lerp(a: Pt, b: Pt, t: float) -> Pt:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def y_at(curve: Sequence[Pt], x: float) -> float:
    """The y of a left-to-right polyline at ``x`` (clamped to its ends)."""
    i = bisect_left(curve, (x, -math.inf))
    if i <= 0:
        return curve[0][1]
    if i >= len(curve):
        return curve[-1][1]
    (x0, y0), (x1, y1) = curve[i - 1], curve[i]
    return y0 if x1 == x0 else y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def teardrop(nose: Pt, tail: Pt, depth: float, n: int = 8) -> list[Pt]:
    """A slim canoe from ``nose`` to ``tail``, ``depth`` thick, bulging downwards."""
    (x1, y1), (x0, y0) = nose, tail
    dx = x1 - x0
    upper = bezier(
        (x0, y0), (x0 + dx * 0.4, y0 - depth * 0.1), (x1 - dx * 0.2, y1 - depth * 0.3), (x1, y1), n
    )
    lower = bezier(
        (x1, y1), (x1 - dx * 0.1, y1 + depth * 0.9), (x0 + dx * 0.45, y0 + depth), (x0, y0), n
    )
    return upper + lower[1:-1]


# -- fuselage ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Frame:
    """The fuselage: its outline as two left-to-right curves, and the key stations."""

    length: float
    depth: float
    nose: float
    tail: float
    top: float
    """Crown of the constant section (the hump, if any, rises above it)."""
    bottom: float
    crown: tuple[Pt, ...]
    keel: tuple[Pt, ...]
    hump: float
    """Height of the forward upper deck above the crown (0: none)."""

    def roof(self, x: float) -> float:
        return y_at(self.crown, x)

    def floor(self, x: float) -> float:
        return y_at(self.keel, x)

    def outline(self) -> list[Pt]:
        return [*self.crown, *reversed(self.keel)]


def _nose_top(style: str, length: float, n: float, top: float, depth: float) -> list[Pt]:
    """The upper nose line from the end of the crown to the tip: roof, windscreen, radome."""
    x0 = length - n
    if style == "smooth":
        tip = depth * 0.1
        return bezier(
            (x0, top),
            (length - n * 0.5, top),
            (length - n * 0.03, tip - depth * 0.46),
            (length, tip),
        )
    # a roof that breaks gently into the windscreen, then the upper radome line
    brow, drop, tip, fall, reach = {
        "round": (0.5, 0.13, 0.1, 0.32, 0.0),
        "pointed": (0.55, 0.11, 0.13, 0.22, 0.03),
        "sharp": (0.6, 0.1, 0.16, 0.15, 0.07),
    }[style]
    w = (length - n * brow, top + depth * drop)
    c = (length - n * (brow + 0.12), top + depth * (drop - 0.085))
    roof = bezier((x0, top), (length - n * (brow + 0.26), top), c, w, 10)
    k = 1.7
    after = (w[0] + (w[0] - c[0]) * k, w[1] + (w[1] - c[1]) * k)
    tip_y = depth * tip
    radome = bezier(w, after, (length - n * reach, tip_y - depth * fall), (length, tip_y))
    return roof + radome[1:]


@lru_cache(maxsize=64)
def frame(p: Profile) -> Frame:
    s = p.series
    length, depth = p.length_m, s.height
    top, bottom = -depth / 2, depth / 2
    n, t = s.nose * depth, s.tail * depth
    up = 0.1 if s.engines == "rear" else 0.2
    yt, e = -depth * up, depth * 0.07
    crown = bezier(
        (0.0, yt - e), (t * 0.22, yt - e - depth * 0.1), (t * 0.42, top), (t * 0.68, top), 12
    )
    hump = depth * 0.19 if s.hump else 0.0
    nose_from = top
    if hump:
        aft = length * (1 - s.hump)
        ramp = length * 0.085
        crown += bezier(
            (aft - ramp, top),
            (aft - ramp * 0.55, top),
            (aft - ramp * 0.45, top - hump),
            (aft, top - hump),
            10,
        )
        nose_from = top - hump
        n_top = n * 1.25
    else:
        n_top = n
    crown += _nose_top(s.nose_style, length, n_top, nose_from, depth + hump)
    tip_y = crown[-1][1]
    sharp = s.nose_style == "sharp"
    chin = bezier(
        (length, tip_y),
        (
            length - n * (0.06 if sharp else 0.02),
            tip_y + (bottom - tip_y) * (0.5 if sharp else 0.62),
        ),
        (length - n * 0.45, bottom),
        (length - n * 1.2, bottom),
    )
    keel = bezier(
        (0.0, yt + e), (t * 0.3, yt + e + depth * 0.17), (t * 0.72, bottom), (t * 1.15, bottom), 12
    )
    if s.ramp:
        # A recessed tailgate and a long flat cargo floor ahead of it.
        keel = bezier(
            (0, yt + e), (t * 0.15, yt + e), (t * 0.24, yt + e), (t * 0.31, yt + depth * 0.15), 6
        )
        keel += [(t * 0.79, bottom - depth * 0.035), (t * 0.88, bottom)]
    keel += reversed(chin[:-1])
    return Frame(length, depth, n, t, top, bottom, tuple(crown), tuple(keel), hump)


# -- lifting surfaces ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Surface:
    """A wing or tailplane half as it projects in side view (the near side)."""

    root_le: Pt
    tip_le: Pt
    root_chord: float
    tip_chord: float
    thick: float
    """Thickness at the root."""
    cranked: bool = False
    soft: bool = False
    """Drawn as a rounded aerofoil (an unswept wing seen almost end-on)."""

    @property
    def tip_te(self) -> Pt:
        return (self.tip_le[0] - self.tip_chord, self.tip_le[1])

    @property
    def root_te(self) -> Pt:
        return (self.root_le[0] - self.root_chord, self.root_le[1])

    def le(self, t: float) -> Pt:
        return lerp(self.root_le, self.tip_le, t)

    def te(self, t: float) -> Pt:
        """The trailing edge: straight inboard of the crank, swept outboard of it."""
        if not self.cranked:
            return lerp(self.root_te, self.tip_te, t)
        trapezoid = (self.root_le[0] - self.root_chord * 0.72, self.root_le[1])
        kink = lerp(trapezoid, self.tip_te, KINK)
        if t >= KINK:
            return lerp(trapezoid, self.tip_te, t)
        return lerp(self.root_te, kink, t / KINK)

    def chord(self, t: float) -> float:
        return self.le(t)[0] - self.te(t)[0]

    def outline(self) -> list[Pt]:
        (xr, yr), (xt, yt) = self.root_le, self.tip_le
        thin = max(
            self.thick * self.tip_chord / max(self.root_chord, 0.01) * 0.8, self.thick * 0.45
        )
        if self.soft:
            c, ct = self.root_chord, self.tip_chord
            pts = bezier(
                (xr, yr),
                (xr, yr - self.thick * 0.8),
                (xr - c * 0.3, yt - thin * 0.7),
                (xt - ct * 0.4, yt - thin * 0.55),
                10,
            )
            pts += bezier(
                (xt - ct * 0.4, yt - thin * 0.55),
                (xt - ct * 0.7, yt - thin * 0.4),
                (xt - ct * 0.9, yt - thin * 0.1),
                (xt - ct, yt),
                6,
            )[1:]
            return [*pts, self.root_te, (xr - c * 0.4, yr + self.thick * 0.45)]
        if not self.cranked and abs(yt - yr) < self.thick:  # edge-on: the hull of root and tip
            return [
                (xr, yr),
                (xr - self.root_chord * 0.08, yr - self.thick * 0.38),
                (xr - self.root_chord * 0.3, yr - self.thick * 0.55),
                (xt - self.tip_chord * 0.35, yt - thin * 0.55),
                (xt - self.tip_chord * 0.85, yt - thin * 0.3),
                self.tip_te,
                (xt - self.tip_chord * 0.5, yt + thin * 0.4),
                (xr - self.root_chord * 0.45, yr + self.thick * 0.45),
                (xr - self.root_chord * 0.1, yr + self.thick * 0.3),
            ]
        pts = [
            (xr, yr),
            (xr - self.root_chord * 0.07, yr - self.thick * 0.36),
            (xr - self.root_chord * 0.25, yr - self.thick * 0.55),
            (xt - self.tip_chord * 0.3, yt - thin * 0.5),
            self.tip_te,
        ]
        if self.cranked:
            pts.append(self.te(KINK))
        pts += [self.root_te, (xr - self.root_chord * 0.4, yr + self.thick * 0.45)]
        return pts


@lru_cache(maxsize=64)
def wing(p: Profile, *, far: bool = False) -> Surface:
    s, f = p.series, frame(p)
    half = s.span / 2 - f.depth * 0.42
    back = half * math.tan(math.radians(s.sweep))
    rise = half * math.tan(math.radians(s.dihedral))
    if s.ramp and s.engines == "turboprop":
        # A shallow angle separates the two hubs on nearly straight wings.
        back += half * 0.09
    if far:
        # A little yaw and elevation expose the far wing behind the fuselage.
        # The offset grows with span, so the roots stay attached to the tube.
        back -= half * 0.24
        rise += half * 0.059
    xr = f.length * (1 - s.wing_at)
    high = s.wing == "high"
    thick = s.root * (0.16 if high else 0.13)
    yr = f.top - thick * 0.1 if high else f.depth * 0.3
    return Surface(
        (xr, yr),
        (xr - back, yr - rise),
        s.root,
        s.tip,
        thick,
        cranked=not high,
        soft=high and not s.ramp,
    )


def winglet(p: Profile, *, far: bool = False) -> list[Pt] | None:
    """The wingtip device, standing on the tip chord."""
    s, w = p.series, wing(p, far=far)
    (xt, yt), c, h = w.tip_le, w.tip_chord, s.winglet_h
    if s.winglet == "blended":
        lead = bezier(
            w.le(0.93), (xt - c * 0.1, yt), (xt - h * 0.35, yt - h * 0.3), (xt - h * 0.9, yt - h), 8
        )
        return [
            *lead,
            (xt - h * 0.9 - c * 0.34, yt - h),
            (xt - c - h * 0.12, yt - h * 0.18),
            w.te(0.96),
        ]
    if s.winglet == "raked":
        return [w.le(0.9), (xt - h * 1.5, yt - h * 0.34), (xt - h * 1.62, yt - h * 0.3), w.te(0.94)]
    if s.winglet == "fence":
        return [
            (xt, yt),
            (xt - c * 0.75, yt - h * 0.5),
            (xt - c * 1.05, yt - h * 0.5),
            (xt - c * 0.95, yt),
            (xt - c * 1.05, yt + h * 0.45),
            (xt - c * 0.8, yt + h * 0.45),
        ]
    return None


def flap_fairings(p: Profile) -> list[list[Pt]]:
    """Flap-track fairings: slim canoes under the trailing edge."""
    w = wing(p)
    if p.series.engines != "wing":
        return []
    stations = (0.2, 0.44, 0.68) if p.series.span < 45 else (0.16, 0.36, 0.56, 0.76)  # noqa: PLR2004
    out = []
    for t in stations:
        x, y = w.te(t)
        c = w.chord(t)
        out.append(teardrop((x + c * 0.24, y + c * 0.03), (x - c * 0.14, y + c * 0.04), c * 0.05))
    return out


def belly_fairing(p: Profile) -> list[Pt]:
    """The wing-to-body fairing under the centre section (or a high-wing type's gear pod)."""
    f, w = frame(p), wing(p)
    d = f.depth
    if p.series.wing == "high":
        x0, x1 = w.root_le[0] - w.root_chord - d * 0.5, w.root_le[0] + d * 0.45
        depth, shoulder = d * 0.1, d * 0.2
    else:
        x0, x1 = w.root_le[0] - w.root_chord - d * 0.85, w.root_le[0] + d * 0.8
        depth, shoulder = d * 0.075, d * 0.22
    b = f.bottom
    r = d * 0.7
    pts = bezier(
        (x0, b - d * 0.03),
        (x0 + r * 0.5, b - d * 0.05),
        (x0 + r * 0.6, shoulder),
        (x0 + r, shoulder),
        6,
    )
    pts += bezier(
        (x1 - r, shoulder),
        (x1 - r * 0.6, shoulder),
        (x1 - r * 0.5, b - d * 0.05),
        (x1, b - d * 0.03),
        6,
    )
    pts += bezier(
        (x1, b - d * 0.03),
        (x1 - r * 0.4, b + depth),
        (x1 - r, b + depth),
        (x1 - r * 1.3, b + depth),
        6,
    )
    pts += bezier(
        (x0 + r * 1.3, b + depth),
        (x0 + r, b + depth),
        (x0 + r * 0.4, b + depth),
        (x0, b - d * 0.03),
        6,
    )
    return pts


@dataclass(frozen=True, slots=True)
class Fin:
    outline: tuple[Pt, ...]
    rudder: tuple[Pt, ...]
    tip_le: Pt
    tip_chord: float


@lru_cache(maxsize=64)
def fin(p: Profile) -> Fin:
    """The fin: swept leading edge with a dorsal fillet, a steeper trailing edge, a rudder."""
    s, f = p.series, frame(p)
    h, root = s.fin, s.fin_root
    te = f.depth * (0.3 if s.t_tail else 0.42)
    le = te + root
    lean = math.tan(math.radians(s.fin_sweep))
    tip_le = le - h * lean
    tip_chord = root * s.fin_taper
    tip_te = tip_le - tip_chord
    y0, y1 = f.top, f.top - h
    base = f.top + f.depth * 0.3
    norm = math.hypot(lean, 1.0)
    ux, uy = lean / norm, 1.0 / norm  # down the leading edge
    slant = h * norm
    r = min(tip_chord * 0.22, h * 0.12)
    pts: list[Pt] = [(te, base), (tip_te, y1)]
    pts += bezier(
        (tip_le - r, y1), (tip_le - r * 0.3, y1), (tip_le, y1), (tip_le + ux * r, y1 + uy * r), 5
    )
    fillet = root * 0.26
    start = slant * 0.84
    pts += bezier(
        (tip_le + ux * start, y1 + uy * start),
        (tip_le + ux * slant * 0.93, y1 + uy * slant * 0.93),
        (le + fillet * 0.35, y0 - h * 0.012),
        (le + fillet, y0 + f.depth * 0.012),
        8,
    )
    pts.append((le + fillet, base))
    hinge = 0.3
    rudder = (
        (te, base),
        (tip_te, y1),
        (tip_te + tip_chord * (hinge + 0.04), y1),
        (te + root * hinge, y0),
        (te + root * hinge, base),
    )
    return Fin(tuple(pts), rudder, (tip_le, y1), tip_chord)


@lru_cache(maxsize=64)
def tailplane(p: Profile) -> Surface:
    s, f, v = p.series, frame(p), fin(p)
    half = s.span * 0.165 - f.depth * 0.2
    if s.t_tail:
        chord = v.tip_chord * 1.02
        xr = v.tip_le[0] + chord * 0.04
        # Algebraic tan(30°) avoids libm rounding differences moving tail-tip pixels.
        back = half * (math.sqrt(3.0) / 3.0)
        yr = v.tip_le[1] + chord * 0.02
        return Surface((xr, yr), (xr - back, yr + half * 0.02), chord, chord * 0.5, chord * 0.17)
    chord = s.fin_root * 0.68
    xr = f.depth * 0.42 + s.fin_root * 0.74
    back = half * math.tan(math.radians(s.sweep + 6.0))
    rise = half * math.tan(math.radians(7.0))
    yr = -f.depth * 0.13
    return Surface((xr, yr), (xr - back, yr - rise), chord, chord * 0.36, chord * 0.1)


# -- engines -------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Nacelle:
    """A turbofan pod: intake at ``x`` (the lip), axis at ``cy``, radius ``r``, length ``n``."""

    x: float
    cy: float
    r: float
    n: float
    pylon: tuple[Pt, ...] | None

    @property
    def fan_exit(self) -> float:
        return self.x - self.n * 0.68

    def cowl(self) -> list[Pt]:
        x, cy, r = self.x, self.cy, self.r
        fl = self.n * 0.68
        top = bezier(
            (x + r * 0.05, cy - r * 0.82),
            (x - fl * 0.05, cy - r * 1.0),
            (x - fl * 0.22, cy - r * 1.02),
            (x - fl * 0.42, cy - r),
            8,
        )
        top += bezier(
            (x - fl * 0.42, cy - r),
            (x - fl * 0.7, cy - r * 0.97),
            (x - fl * 0.9, cy - r * 0.86),
            (x - fl, cy - r * 0.78),
            6,
        )[1:]
        low = bezier(
            (x - fl, cy + r * 0.78),
            (x - fl * 0.9, cy + r * 0.86),
            (x - fl * 0.7, cy + r * 0.97),
            (x - fl * 0.42, cy + r),
            6,
        )
        low += bezier(
            (x - fl * 0.42, cy + r),
            (x - fl * 0.22, cy + r * 1.02),
            (x - fl * 0.05, cy + r * 1.0),
            (x - r * 0.05, cy + r * 0.82),
            8,
        )[1:]
        face = bezier(
            (x - r * 0.05, cy + r * 0.82),
            (x + r * 0.03, cy + r * 0.4),
            (x + r * 0.08, cy - r * 0.4),
            (x + r * 0.05, cy - r * 0.82),
            6,
        )
        return top + low + face[1:-1]

    def lip(self) -> list[Pt]:
        """The intake lip: a narrow band at the front of the cowl."""
        x, cy, r = self.x, self.cy, self.r
        w = r * 0.2
        return [
            (x + r * 0.05, cy - r * 0.82),
            (x - w, cy - r * 0.95),
            (x - w - r * 0.1, cy + r * 0.95),
            (x - r * 0.05, cy + r * 0.82),
            (x + r * 0.04, cy + r * 0.4),
            (x + r * 0.07, cy - r * 0.4),
        ]

    def split(self) -> list[Pt]:
        """The fan-cowl / thrust-reverser split line."""
        x, cy, r = self.x - self.n * 0.33, self.cy, self.r
        return bezier(
            (x, cy - r * 0.99),
            (x - r * 0.1, cy - r * 0.4),
            (x - r * 0.1, cy + r * 0.4),
            (x, cy + r * 0.99),
            6,
        )

    def core(self) -> list[Pt]:
        x0, x1, cy, r = self.fan_exit, self.x - self.n * 0.9, self.cy, self.r
        return [
            (x0 + r * 0.1, cy - r * 0.56),
            (x1, cy - r * 0.36),
            (x1, cy + r * 0.36),
            (x0 + r * 0.1, cy + r * 0.56),
        ]

    def plug(self) -> list[Pt]:
        x1, cy, r = self.x - self.n * 0.9, self.cy, self.r
        return [(x1 + r * 0.05, cy - r * 0.2), (self.x - self.n, cy), (x1 + r * 0.05, cy + r * 0.2)]


def tail_engine(p: Profile) -> Nacelle | None:
    """The centreline engine runs through the base of the fin, above the tail cone."""
    s, f = p.series, frame(p)
    if not s.centre_engine:
        return None
    r = s.engine_d * 0.51
    return Nacelle(s.fin_root * 1.23, f.top - r * 1.32, r, s.fin_root * 1.19, None)


def nacelles(p: Profile, *, far: bool = False) -> list[Nacelle]:
    """Turbofans on one wing, inboard first, or the visible aft pod."""
    s, f = p.series, frame(p)
    r, n = s.engine_d / 2, s.engine_len
    if s.engines == "rear":
        x = f.tail + n * 0.92
        return [Nacelle(x, -f.depth * 0.2, r, n, None)]
    if s.engines != "wing":
        return []
    w = wing(p, far=far)
    stations = (0.31,) if s.pods == 1 else (0.3, 0.63)
    out = []
    for i, t in enumerate(stations):
        k = 1.0 if i == 0 else 0.94  # the outboard pod: further aft, higher, a touch smaller
        rr, nn = r * k, n * k
        lx, ly = w.le(t)
        x, cy = lx + nn * s.engine_lead, ly + rr * 1.1 + w.thick * 0.12
        pylon = (
            (x - nn * 0.2, cy - rr * 0.9),
            (lx + nn * 0.06, ly - w.thick * 0.02),
            (lx - nn * 0.42, ly + w.thick * 0.2),
            (x - nn * 0.74, cy - rr * 0.6),
        )
        out.append(Nacelle(x, cy, rr, nn, pylon))
    return out


@dataclass(frozen=True, slots=True)
class PropEngine:
    body: tuple[Pt, ...]
    spinner: tuple[Pt, ...]
    exhaust: tuple[Pt, ...]
    hub: Pt
    radius: float


def prop_engines(p: Profile, *, far: bool = False) -> list[PropEngine]:
    """The two stations on a four-engine transport project onto the same short chord."""
    stations = (0.30,) if p.pods == 1 else (0.30, 0.68)
    return [e for station in stations if (e := prop_engine(p, station=station, far=far))]


def prop_engine(p: Profile, *, station: float = 0.30, far: bool = False) -> PropEngine | None:
    """A turboprop nacelle under a high wing: spinner, chin intake, tapering aft past the wing."""
    s = p.series
    if s.engines != "turboprop":
        return None
    w = wing(p, far=far)
    r, n = s.engine_d / 2, s.engine_len
    lx, ly = w.le(station)
    x = lx + n * s.engine_lead
    ty = ly + r * 1.05  # the thrust line
    aft = x - n
    under = ly + w.thick * 0.25
    body = bezier(
        (x - r * 0.1, ty - r * 0.62),
        (x - n * 0.12, ty - r * 0.95),
        (lx + n * 0.12, ly - w.thick * 0.5),
        (lx - w.root_chord * 0.12, ly - w.thick * 0.5),
        8,
    )
    body += [(aft + n * 0.3, under - w.thick * 0.2)]
    body += bezier(
        (aft, under + r * 0.25),
        (aft + n * 0.2, under + r * 0.9),
        (aft + n * 0.42, ty + r * 1.15),
        (x - n * 0.3, ty + r * 1.15),
        8,
    )
    body += bezier(
        (x - n * 0.3, ty + r * 1.15),
        (x - n * 0.12, ty + r * 1.15),
        (x - n * 0.04, ty + r * 1.05),
        (x - r * 0.1, ty + r * 0.8),
        6,
    )[1:]
    spinner = bezier(
        (x - r * 0.1, ty - r * 0.5),
        (x + r * 0.5, ty - r * 0.45),
        (x + r * 1.05, ty - r * 0.12),
        (x + r * 1.1, ty),
        6,
    )
    spinner += bezier(
        (x + r * 1.1, ty),
        (x + r * 1.05, ty + r * 0.12),
        (x + r * 0.5, ty + r * 0.45),
        (x - r * 0.1, ty + r * 0.5),
        6,
    )[1:]
    ex = aft + n * 0.34
    exhaust = (
        (ex, under + r * 0.5),
        (ex - r * 1.3, under + r * 0.62),
        (ex - r * 1.3, under + r * 0.95),
        (ex + r * 0.2, under + r * 0.95),
    )
    return PropEngine(tuple(body), tuple(spinner), exhaust, (x + r * 0.25, ty), s.prop / 2)
