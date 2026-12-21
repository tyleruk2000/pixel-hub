"""Drawing a fixed-wing transport from its geometry, in colour or as a paper line drawing.

Detail is tied to scale (pixels per metre): cabin windows, doors, panel lines,
flap-track fairings and cowl splits appear only where they resolve cleanly, and
drop out entirely below that rather than smearing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pixelhub.apps.aircraft_profiles import geometry as g
from pixelhub.apps.aircraft_profiles.canvas import INK, PAPER
from pixelhub.sdk.vector import mix

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pixelhub.apps.aircraft_profiles.canvas import Canvas
    from pixelhub.apps.aircraft_profiles.catalog import Profile
    from pixelhub.render import RGB

Pt = tuple[float, float]
Stops = tuple[tuple[float, "RGB"], ...]
WHITE: RGB = (255, 255, 255)
EDGE: RGB = (112, 120, 134)
PANEL: RGB = (176, 182, 192)
"""Soft panel and door lines on the skin."""
GLASS: RGB = (34, 42, 54)
WINDOW: RGB = (72, 82, 98)
SKIN: Stops = (
    (0.0, (222, 226, 233)),
    (0.1, (246, 248, 250)),
    (0.24, (255, 255, 255)),
    (0.5, (238, 241, 245)),
    (0.78, (208, 213, 221)),
    (1.0, (168, 175, 187)),
)
WING: Stops = ((0.0, (198, 203, 211)), (1.0, (152, 159, 171)))
COWL: Stops = (
    (0.0, (226, 230, 236)),
    (0.22, (252, 253, 254)),
    (0.55, (226, 230, 236)),
    (1.0, (160, 167, 179)),
)
LIP: Stops = ((0.0, (190, 196, 205)), (0.25, (236, 239, 243)), (1.0, (132, 139, 151)))
HOT: Stops = ((0.0, (150, 156, 166)), (0.3, (176, 181, 190)), (1.0, (96, 102, 113)))
DARK: RGB = (78, 84, 95)

# Level of detail, in pixels per metre.
LOD_FAR_WING = 180
"""Minimum fuselage length (px) that resolves a pair of offset engine lips."""
LOD_FAIRINGS = 8.0
LOD_PAPER_FAIRINGS = 15.0
LOD_BELLY = 4.5
LOD_RUDDER = 3.2
LOD_LIP = 3.6
LOD_SPLIT = 8.0
LOD_DOORS = 6.5
LOD_PAPER_DOORS = 8.5
LOD_PANELS = 11.0
LOD_MULLIONS = 9.0
LOD_CHEATLINE = 9.0
WINDOW_PITCH_PX = 4.6
"""Cabin windows are drawn one by one from this pitch (pixels)..."""
WINDOW_PITCH_PAPER = 4.6
WINDOW_LINE_PX = 9.0
"""...and as a soft line while the fuselage is at least this deep (pixels); else not at all."""


def part(
    c: Canvas,
    pts: Sequence[Pt],
    stops: Stops,
    *,
    span: tuple[float, float] | None = None,
    hatch: bool = False,
    edge: RGB = EDGE,
) -> None:
    """One closed part: shaded with a hairline edge, or white with an ink outline on paper."""
    if c.paper:
        c.fill(pts, PAPER)
        if hatch:
            c.hatch(pts)
        c.stroke(pts, INK, closed=True)
    else:
        c.shade(pts, stops, span)
        c.stroke(pts, edge, closed=True)


def tones(colour: RGB) -> Stops:
    """The fin gradient: the accent, a little lighter at the tip and darker at the root."""
    return ((0.0, mix(colour, WHITE, 0.16)), (0.6, colour), (1.0, mix(colour, (0, 0, 0), 0.2)))


def draw(c: Canvas, p: Profile, accent: RGB) -> None:
    s = p.series
    if c.px(p.length_m) >= LOD_FAR_WING:
        _far_side(c, p)
    _fin(c, p, accent)
    if centre := g.tail_engine(p):
        _nacelle(c, centre)
    _fuselage(c, p, accent)
    if not s.t_tail:
        _blade(c, g.tailplane(p))
    if s.engines == "rear":
        for pod in g.nacelles(p):
            _nacelle(c, pod)
    _wing(c, p)
    for engine in g.prop_engines(p):
        _prop_engine(c, engine)
    if s.engines == "wing":
        for pod in g.nacelles(p):
            _nacelle(c, pod)


def _far_side(c: Canvas, p: Profile) -> None:
    """Muted, simplified structure, occluded by the airframe and near wing."""
    shadow = ((0.0, (140, 153, 171)), (1.0, (84, 95, 112)))
    part(c, g.wing(p, far=True).outline(), shadow)
    if tip := g.winglet(p, far=True):
        part(c, tip, shadow)
    if p.engines == "wing":
        for pod in reversed(g.nacelles(p, far=True)):
            if pod.pylon:
                part(c, pod.pylon, shadow)
            part(c, pod.core(), shadow)
            part(c, pod.cowl(), shadow)
    for engine in reversed(g.prop_engines(p, far=True)):
        part(c, engine.body, shadow)
        part(c, engine.spinner, shadow)
        propeller(c, engine.hub, engine.radius)


def _blade(c: Canvas, surface: g.Surface) -> None:
    part(c, surface.outline(), WING)
    lit = not c.paper and c.px(surface.root_chord) > 14  # noqa: PLR2004 - the leading-edge light
    if lit and abs(surface.tip_le[1] - surface.root_le[1]) > surface.thick:
        c.stroke([surface.root_le, surface.tip_le], (226, 230, 236), 0.8)
        c.stroke([surface.root_le, surface.tip_le, surface.tip_te], EDGE)


def _fin(c: Canvas, p: Profile, accent: RGB) -> None:
    s = p.series
    v = g.fin(p)
    span = (v.tip_le[1], g.frame(p).top)
    if c.paper:
        c.fill(v.outline, PAPER)
        c.hatch(v.outline)
        if c.ppm >= LOD_RUDDER:
            c.fill(v.rudder, PAPER)
            c.stroke(v.rudder[1:4], INK)
        c.stroke(v.outline, INK, closed=True)
    else:
        c.shade(v.outline, tones(accent), span)
        if c.ppm >= LOD_RUDDER:
            c.shade(v.rudder, tones(mix(accent, (0, 0, 0), 0.1)), span)
            c.stroke(v.rudder[2:4], mix(accent, (0, 0, 0), 0.38), 0.8)
        c.stroke(v.outline, mix(accent, (0, 0, 0), 0.42), closed=True)
    if s.t_tail:
        stab = g.tailplane(p)
        _blade(c, stab)


def _fuselage(c: Canvas, p: Profile, accent: RGB) -> None:
    s, f = p.series, g.frame(p)
    d = f.depth
    body = f.outline()
    span = (f.top - f.hump, f.bottom + d * 0.06)
    fairing = g.belly_fairing(p) if s.wing == "low" or s.gear_pod else None
    if c.paper and c.ppm < LOD_BELLY:
        fairing = None
    if c.paper:
        if fairing:
            c.fill(fairing, PAPER)
            c.stroke(fairing, INK, closed=True)
        c.fill(body, PAPER)
    else:
        if fairing:
            c.shade(fairing, SKIN, span)
            c.stroke(fairing, EDGE, closed=True)
        c.shade(body, SKIN, span)
    if fairing and c.ppm >= LOD_BELLY:  # its upper edge, over the skin
        top = [pt for pt in fairing if pt[1] < f.bottom - d * 0.035]
        c.stroke(top, INK if c.paper else PANEL, 0.8)
    if s.ramp:
        _cargo(c, p)
    else:
        _cabin(c, p, accent)
    _cockpit(c, p)
    ink = INK if c.paper else PANEL
    if c.ppm >= LOD_PANELS:
        n = f.nose
        x = f.length - n * 0.2
        c.stroke(  # the radome joint
            g.bezier(
                (x, f.roof(x)),
                (x + n * 0.03, f.roof(x) * 0.4),
                (x + n * 0.03, f.floor(x) * 0.6),
                (x, f.floor(x)),
                6,
            ),
            ink,
            0.8,
        )
        x0, x1 = f.length - n * 1.02, f.length - n * 0.62  # the nose gear doors
        y = f.bottom - d * 0.045
        c.stroke(
            [(x0, f.bottom), (x0 + d * 0.03, y), (x1 - d * 0.04, y), (x1, f.floor(x1))], ink, 0.8
        )
    c.stroke(body, INK if c.paper else EDGE, closed=True)
    # the APU exhaust at the tip of the tail cone
    (_, y0), (_, y1) = f.crown[0], f.keel[0]
    mid, half = (y0 + y1) / 2, (y1 - y0) / 2
    c.fill(
        [
            (0.0, mid - half * 0.7),
            (-d * 0.05, mid - half * 0.5),
            (-d * 0.05, mid + half * 0.5),
            (0.0, mid + half * 0.7),
        ],
        INK if c.paper else DARK,
    )


def _cargo(c: Canvas, p: Profile) -> None:
    """Ramp seam, loadmaster door, two small round windows and a gear fairing."""
    f = g.frame(p)
    d = f.depth
    ink = INK if c.paper else EDGE
    if c.px(d) < 16:  # noqa: PLR2004
        return
    seam = [
        (f.tail * 0.31, -d * 0.05),
        (f.tail * 0.72, d * 0.12),
        (f.tail * 0.80, d * 0.17),
        (f.tail * 0.82, d * 0.46),
    ]
    c.stroke(seam, ink)
    x = f.length - f.nose - d * 0.29
    if c.px(d) >= 28:  # noqa: PLR2004
        c.stroke(_rounded(x, -d * 0.18, x + d * 0.19, d * 0.22, d * 0.04), ink, closed=True)
        # Aft jump door and a panel split above the main landing gear.
        aft = f.tail * 0.87
        c.stroke(
            _rounded(aft - d * 0.11, -d * 0.18, aft + d * 0.11, d * 0.25, d * 0.03),
            ink,
            closed=True,
        )
        wing = g.wing(p)
        mid = wing.root_le[0] - wing.root_chord * 0.5
        c.stroke(
            [
                (mid - d * 0.45, d * 0.25),
                (mid + d * 0.45, d * 0.25),
                (mid + d * 0.54, d * 0.42),
                (mid - d * 0.54, d * 0.42),
            ],
            ink if c.paper else PANEL,
            closed=True,
        )
    for cx in (x + d * 0.095, f.tail * 0.87):
        c.ellipse(cx, -d * 0.10, d * 0.033, d * 0.033, INK if c.paper else GLASS)


def _door_xs(p: Profile, width: float) -> list[float]:
    s, f = p.series, g.frame(p)
    if s.doors <= 0:
        return []
    first = f.length - f.nose * 1.02 - width
    last = f.tail * 0.74
    if s.engines == "rear":
        return [first]
    if s.doors == 1:
        return [first]
    step = (first - last) / (s.doors - 1)
    return [last + step * i for i in range(s.doors)]


def _cabin(c: Canvas, p: Profile, accent: RGB) -> None:  # noqa: PLR0912, PLR0915 - one pass
    """Window rows, doors and the cheatline."""
    s, f = p.series, g.frame(p)
    d = f.depth
    paper = c.paper
    wide = d > 5.0  # noqa: PLR2004
    door_w, door_h = (1.07, 1.9) if wide else (0.82, 1.82)
    if d < 3.0:  # noqa: PLR2004 - regional and business jets: a low door
        door_w, door_h = 0.75, min(1.6, d * 0.6)
    rows = [-d * 0.11] if s.decks == 1 else [-d * 0.27, d * 0.03]
    if s.wing == "high":
        rows = [-d * 0.08]
    main = rows[-1]
    doors = _door_xs(p, door_w)
    w_w, w_h = s.window
    start = (doors[0] if len(doors) > 1 else f.tail * 0.9) + door_w + 0.5
    end = (doors[-1] if doors else f.length - f.nose * 1.05) - 0.45
    pods = g.nacelles(p)
    if s.engines == "rear" and pods:
        start = max(start, pods[0].x + 0.6)
    hatches: list[float] = []
    if p.family.value == "narrowbody":  # overwing exits
        wg = g.wing(p)
        hx = wg.root_le[0] - wg.root_chord * 0.5
        hatches = [hx, hx + 0.95]
    pitch_px = c.px(s.window_pitch)
    each = pitch_px >= (WINDOW_PITCH_PAPER if paper else WINDOW_PITCH_PX)
    show_doors = c.ppm >= (LOD_PAPER_DOORS if paper else LOD_DOORS)
    ink = INK if paper else WINDOW
    spans = [(y, start, end) for y in rows]
    if f.hump:  # the upper deck's own short row
        aft = f.length * (1 - s.hump)
        spans.append((f.top - f.hump + d * 0.42, aft + 1.0, f.length - f.nose * 1.5))
    for y, x0, x1 in spans:
        if each:
            x = x1 - s.window_pitch * 0.5
            while x > x0:
                blocked = (
                    show_doors
                    and y in rows
                    and any(dx - 0.3 < x < dx + door_w + 0.3 for dx in doors)
                )
                if not blocked:
                    if c.px(w_w) >= (8 if paper else 5):  # large enough to round
                        c.ellipse(x, y, w_w / 2, w_h / 2, ink)
                        if c.px(w_w) >= 9 and not paper:  # noqa: PLR2004
                            c.ellipse(x, y, w_w / 2, w_h / 2, EDGE, outline=0.7)
                    else:
                        c.box(x - w_w / 2, y - w_h / 2, x + w_w / 2, y + w_h / 2, ink)
                x -= s.window_pitch
        elif c.px(d) >= WINDOW_LINE_PX and not paper:
            c.stroke([(x0, y), (x1, y)], mix(WINDOW, (238, 241, 245), 0.45), 0.9)
        elif c.px(d) >= WINDOW_LINE_PX * 1.6:
            c.stroke([(x0, y), (x1, y)], ink)
    if not paper and c.ppm >= LOD_CHEATLINE and p.family.value != "light":
        y = main + w_h * 0.5 + d * 0.085
        x0 = f.tail * 0.55
        x1 = f.length - f.nose * 0.75
        c.stroke([(x0, y), (x1, y)], mix(accent, (232, 235, 240), 0.5), 0.7)
    if show_doors:
        line = INK if paper else mix(PANEL, EDGE, 0.35)
        top = main - door_h * 0.52
        for x in doors:
            r = door_w * 0.16
            c.stroke(_rounded(x, top, x + door_w, top + door_h, r), line, 0.8, closed=True)
            if not paper and c.px(door_w) >= 10:  # noqa: PLR2004 - the door's own small window
                c.ellipse(x + door_w / 2, main, w_w * 0.36, w_h * 0.4, WINDOW)
        for x in hatches:
            c.stroke(_rounded(x, main - 0.55, x + 0.5, main + 0.45, 0.1), line, 0.8, closed=True)


def _rounded(x0: float, y0: float, x1: float, y1: float, r: float) -> list[Pt]:
    return [
        (x0 + r, y0),
        (x1 - r, y0),
        (x1, y0 + r),
        (x1, y1 - r),
        (x1 - r, y1),
        (x0 + r, y1),
        (x0, y1 - r),
        (x0, y0 + r),
    ]


def _cockpit(c: Canvas, p: Profile) -> None:
    """The flight-deck glazing, following the nose line; its lower edge varies by style."""
    s, f = p.series, g.frame(p)
    d = f.depth + f.hump
    n = f.nose * (1.25 if f.hump else 1.0)
    style = s.nose_style
    aft, front, inset, sill = {
        "round": (0.76, 0.31, 0.05, 0.21),
        "pointed": (0.8, 0.36, 0.05, 0.2),
        "smooth": (0.74, 0.34, 0.05, 0.21),
        "sharp": (0.82, 0.44, 0.05, 0.21),
    }[style]
    if s.ramp:
        aft, front, inset, sill = 0.91, 0.32, 0.075, 0.18
    if s.decks > 1:  # a flight deck between the two cabin decks
        aft, front, inset = 0.62, 0.3, 0.2
    xa, xf = f.length - n * aft, f.length - n * front
    steps = 8
    top = [(xa + (xf - xa) * i / steps, 0.0) for i in range(1, steps + 1)]
    top = [(x, f.roof(x) + d * inset) for x, _ in top]
    ya = f.roof(xa) + d * inset
    low_a, low_f = ya + d * sill, top[-1][1] + d * 0.035
    nose_pt = (xf + n * 0.035, low_f + d * 0.012)
    if style == "pointed":  # a V in the lower edge
        lower = [
            nose_pt,
            (xa + (xf - xa) * 0.58, low_a + d * 0.045),
            (xa + (xf - xa) * 0.3, low_a + d * 0.01),
            (xa, low_a - d * 0.03),
        ]
    elif style == "smooth":  # one sweeping pane
        lower = g.bezier(
            nose_pt,
            (xa + (xf - xa) * 0.7, low_a + d * 0.05),
            (xa + (xf - xa) * 0.3, low_a + d * 0.02),
            (xa + n * 0.03, low_a - d * 0.03),
            6,
        )
    else:
        lower = [nose_pt, (xa + (xf - xa) * 0.72, low_a), (xa, low_a)]
    glass = [(xa, ya + d * 0.07), (xa + (xf - xa) * 0.1, ya), *top, *lower]
    if c.paper:
        c.fill(glass, INK)
    else:
        c.shade(glass, ((0.0, (58, 70, 88)), (1.0, GLASS)))
    if (s.ramp or c.ppm >= LOD_MULLIONS) and c.px(xf - xa) >= 12:  # noqa: PLR2004
        skin = PAPER if c.paper else (224, 228, 234)
        for t in (0.36, 0.66):
            x = xa + (xf - xa) * t
            c.stroke(
                [(x - d * 0.012, f.roof(x) + d * inset - 0.02), (x + d * 0.02, low_a + d * 0.06)],
                skin,
                1.0,
            )


def _wing(c: Canvas, p: Profile) -> None:
    s = p.series
    w = g.wing(p)
    paper = c.paper
    tip = g.winglet(p)
    if tip is not None and s.winglet != "blended":
        part(c, tip, WING)
    part(c, w.outline(), WING)
    if c.ppm >= (LOD_PAPER_FAIRINGS if paper else LOD_FAIRINGS):
        for canoe in g.flap_fairings(p):
            part(c, canoe, ((0.0, (206, 211, 219)), (1.0, (140, 147, 159))))
    if tip is not None and s.winglet == "blended":
        part(c, tip, ((0.0, (244, 246, 249)), (1.0, (196, 201, 210))))
    if paper:
        return
    if w.cranked and c.px(w.root_chord) > 14:  # noqa: PLR2004 - light along the leading edge
        a, b = w.le(0.02), w.le(0.97)
        c.stroke([(a[0] - 0.12, a[1] + 0.04), (b[0] - 0.1, b[1] + 0.03)], (228, 232, 238), 0.9)
        c.stroke([w.root_le, w.tip_le], EDGE)
    if w.cranked and c.ppm >= LOD_PANELS:  # the flap line
        c.stroke(
            [lerp_chord(w, 0.06, 0.3), lerp_chord(w, 0.94, 0.3)],
            mix(EDGE, (176, 182, 192), 0.5),
            0.7,
        )


def lerp_chord(w: g.Surface, t: float, back: float) -> Pt:
    """A point at span ``t``, ``back`` of the chord ahead of the trailing edge."""
    return g.lerp(w.te(t), w.le(t), back)


def _nacelle(c: Canvas, pod: g.Nacelle) -> None:
    paper = c.paper
    r = pod.r
    span = (pod.cy - r, pod.cy + r)
    if pod.pylon is not None:
        part(c, pod.pylon, WING)
    detailed = c.px(r) >= 3.5  # noqa: PLR2004
    if detailed:
        part(c, pod.plug(), ((0.0, DARK), (1.0, DARK)))
        part(c, pod.core(), HOT, span=(pod.cy - r * 0.56, pod.cy + r * 0.56))
    else:
        core = [pod.core()[0], pod.plug()[1], pod.core()[3]]
        part(c, core, HOT)
    cowl = pod.cowl()
    part(c, cowl, COWL, span=span, hatch=True)
    if c.ppm >= LOD_LIP:
        lip = pod.lip()
        if paper:
            c.fill(lip, PAPER)
            c.stroke(lip[1:3], INK)
        else:
            c.shade(lip, LIP, span)
            c.stroke(lip[1:3], mix(EDGE, WHITE, 0.3), 0.7)
        c.stroke(cowl, INK if paper else EDGE, closed=True)
    if c.ppm >= LOD_SPLIT and not paper:
        c.stroke(pod.split(), PANEL, 0.8)
    elif c.ppm >= LOD_PANELS and paper:
        c.stroke(pod.split(), INK)


def _prop_engine(c: Canvas, e: g.PropEngine) -> None:
    if c.px(e.radius) >= 8:  # noqa: PLR2004
        part(c, e.exhaust, HOT)
    part(c, e.body, COWL, hatch=True)
    propeller(c, e.hub, e.radius)
    part(c, e.spinner, ((0.0, (236, 239, 243)), (1.0, (150, 157, 169))))


def propeller(c: Canvas, hub: Pt, radius: float) -> None:
    """A turning propeller: a faint disc seen edge-on, with the ghost of two blades."""
    x, y = hub
    if c.paper:
        c.stroke([(x, y - radius), (x, y + radius)], INK)
        if c.px(radius) >= 10:  # noqa: PLR2004
            c.ellipse(x, y, radius * 0.05, radius, INK, outline=1.0)
        return
    c.ellipse(x, y, radius * 0.075, radius, (214, 220, 230), alpha=64)
    for sign in (-1.0, 1.0):
        blade = [
            (x - radius * 0.02, y + sign * radius * 0.12),
            (x - radius * 0.045, y + sign * radius * 0.6),
            (x - radius * 0.01, y + sign * radius * 0.97),
            (x + radius * 0.03, y + sign * radius * 0.62),
            (x + radius * 0.02, y + sign * radius * 0.12),
        ]
        c.tint(blade, (70, 76, 88), 120)
