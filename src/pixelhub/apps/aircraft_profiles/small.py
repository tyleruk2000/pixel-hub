"""The two families that are not tube-and-wing transports: helicopters and light singles.

Both are drawn from proportions given as shares of the overall length (x from
the tail, y down from the cabin's centre line), scaled to the type's length.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pixelhub.apps.aircraft_profiles.airframe import (
    COWL,
    DARK,
    EDGE,
    GLASS,
    HOT,
    PANEL,
    SKIN,
    WING,
    part,
    propeller,
    tones,
)
from pixelhub.apps.aircraft_profiles.canvas import INK, PAPER
from pixelhub.apps.aircraft_profiles.geometry import bezier
from pixelhub.sdk.vector import mix

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pixelhub.apps.aircraft_profiles.canvas import Canvas
    from pixelhub.apps.aircraft_profiles.catalog import Profile
    from pixelhub.render import RGB

Pt = tuple[float, float]
GLAZING = ((0.0, (64, 78, 98)), (1.0, GLASS))
TYRE: RGB = (48, 52, 60)
DETAIL_PX = 110
"""Fuselage length (px) from which door lines and other fine detail are drawn."""


def _scaled(pts: Sequence[Pt], k: float) -> list[Pt]:
    return [(x * k, y * k) for x, y in pts]


def _glass(c: Canvas, pts: Sequence[Pt]) -> None:
    if c.paper:  # large panes stay open on paper: an outline, not a black mass
        c.fill(pts, PAPER)
        c.stroke(pts, INK, closed=True)
    else:
        c.shade(pts, GLAZING)
        c.stroke(pts, mix(EDGE, GLASS, 0.4), 0.8, closed=True)


def _tube(c: Canvas, pts: Sequence[Pt], width: float) -> None:
    c.stroke(pts, INK if c.paper else mix(EDGE, DARK, 0.5), width)


# -- helicopter ----------------------------------------------------------------------------------


def helicopter(c: Canvas, p: Profile, accent: RGB) -> None:  # noqa: PLR0915 - one drawing
    """A light twin: cabin pod, cowling, tail boom with fin and tail rotor, rotor disc, skids."""
    k = p.length_m
    paper = c.paper
    px = c.px(k)
    ink = INK if paper else EDGE

    def s(pts: Sequence[Pt]) -> list[Pt]:
        return _scaled(pts, k)

    boom = s(
        [
            (0.53, -0.068),
            (0.13, -0.052),
            (0.075, -0.052),
            (0.075, -0.022),
            (0.14, -0.016),
            (0.48, 0.004),
        ]
    )
    fin = s(
        [
            (0.12, -0.052),
            (0.045, -0.172),
            (0.006, -0.172),
            (0.034, -0.04),
            (0.03, 0.012),
            (0.055, 0.016),
            (0.1, -0.02),
        ]
    )
    stab = s([(0.165, -0.046), (0.27, -0.042), (0.275, -0.034), (0.165, -0.036)])
    # the tail rotor turns behind the fin
    tx, ty, tr = 0.03 * k, -0.105 * k, 0.076 * k
    if paper:
        c.ellipse(tx, ty, tr, tr, INK, outline=1.0)
    else:
        c.ellipse(tx, ty, tr, tr, (214, 220, 230), alpha=52)
        c.ellipse(tx, ty, tr, tr, (176, 182, 194), outline=0.7)
    if paper:
        c.fill(fin, PAPER)
        c.hatch(fin)
        c.stroke(fin, INK, closed=True)
    else:
        c.shade(fin, tones(accent))
        c.stroke(fin, mix(accent, (0, 0, 0), 0.42), closed=True)
    c.ellipse(tx + 0.012 * k, ty, 0.008 * k, 0.008 * k, INK if paper else DARK)
    part(c, boom, SKIN)
    part(c, stab, WING)
    # the engine cowling and the mast fairing, behind the cabin roof
    cowl = bezier((0.46, -0.06), (0.48, -0.118), (0.54, -0.132), (0.62, -0.132), 10)
    cowl += bezier((0.62, -0.132), (0.7, -0.132), (0.75, -0.12), (0.79, -0.09), 10)[1:]
    part(c, s(cowl), COWL)
    if px >= DETAIL_PX:
        part(c, s([(0.455, -0.1), (0.5, -0.108), (0.5, -0.088), (0.455, -0.082)]), HOT)  # exhaust
    cabin = bezier((0.5, -0.07), (0.56, -0.097), (0.62, -0.1), (0.7, -0.1), 8)
    cabin += bezier((0.7, -0.1), (0.85, -0.1), (0.985, -0.055), (1.0, 0.012), 14)[1:]
    cabin += bezier((1.0, 0.012), (1.0, 0.062), (0.93, 0.09), (0.84, 0.093), 10)[1:]
    cabin += bezier((0.6, 0.093), (0.52, 0.09), (0.47, 0.045), (0.46, -0.004), 10)
    cabin += [(0.47, -0.04)]
    part(c, s(cabin), SKIN)
    screen = [
        (0.8, -0.088),
        *bezier((0.8, -0.088), (0.9, -0.084), (0.972, -0.042), (0.984, 0.008), 10),
        (0.9, 0.03),
        (0.825, 0.004),
        (0.8, -0.04),
    ]
    _glass(c, s(screen))
    _glass(
        c, s([(0.665, -0.086), (0.778, -0.086), (0.778, -0.012), (0.675, -0.012), (0.665, -0.025)])
    )
    _glass(c, s([(0.565, -0.078), (0.642, -0.084), (0.642, -0.016), (0.585, -0.016)]))
    if px >= DETAIL_PX:
        _glass(c, s([(0.9, 0.048), (0.972, 0.034), (0.945, 0.066), (0.9, 0.076)]))  # chin window
        line = INK if paper else PANEL
        c.stroke(
            s([(0.655, -0.092), (0.787, -0.092), (0.787, 0.078), (0.655, 0.078)]),
            line,
            0.8,
            closed=True,
        )
        c.stroke(s([(0.545, -0.088), (0.545, 0.078)]), line, 0.8)
    # skids on two cross tubes
    for x in (0.61, 0.83):
        _tube(c, s([(x, 0.09), (x - 0.012 if x < 0.7 else x + 0.012, 0.143)]), 1.8)  # noqa: PLR2004
    _tube(c, s([(0.5, 0.143), (0.9, 0.143), (0.93, 0.138), (0.955, 0.124)]), 2.4)
    # mast, hub and the main rotor: a thin disc seen almost edge-on
    hx, hy = 0.635, -0.162
    radius = 0.47
    _tube(c, s([(hx, -0.13), (hx, hy)]), 2.0)
    if not paper:
        c.ellipse(hx * k, (hy - 0.003) * k, radius * k, 0.009 * k, (214, 220, 230), alpha=58)
    blades = s(
        [(hx - radius, hy - 0.012), (hx - 0.03, hy), (hx + 0.03, hy), (hx + radius, hy - 0.012)]
    )
    c.stroke(blades, ink if paper else (150, 157, 169), 1.2)
    part(
        c,
        s(
            [
                (hx - 0.03, hy - 0.008),
                (hx + 0.03, hy - 0.008),
                (hx + 0.022, hy + 0.01),
                (hx - 0.022, hy + 0.01),
            ]
        ),
        HOT,
    )


# -- light single --------------------------------------------------------------------------------


def light(c: Canvas, p: Profile, accent: RGB) -> None:  # noqa: PLR0915 - one drawing
    """A piston single: cowl and spinner, cabin glazing, fixed tricycle gear; the wing either
    on the cabin roof with a strut, or under the cabin."""
    k = p.length_m
    paper = c.paper
    px = c.px(k)
    high = p.series.wing == "high"

    def s(pts: Sequence[Pt]) -> list[Pt]:
        return _scaled(pts, k)

    fin = [
        (0.23, -0.038),
        *bezier((0.23, -0.038), (0.17, -0.046), (0.13, -0.062), (0.112, -0.085), 6),
        (0.05, -0.19),
        (0.004, -0.19),
        (-0.01, -0.03),
        (-0.006, 0.0),
        (0.05, 0.0),
    ]
    rudder = [(0.004, -0.19), (-0.01, -0.03), (-0.006, 0.0), (0.036, -0.02), (0.032, -0.19)]
    if paper:
        c.fill(s(fin), PAPER)
        c.hatch(s(fin))
        c.fill(s(rudder), PAPER)
        c.stroke(s(rudder[2:5]), INK)
        c.stroke(s(fin), INK, closed=True)
    else:
        c.shade(s(fin), tones(accent))
        c.shade(s(rudder), tones(mix(accent, (0, 0, 0), 0.1)), (-0.19 * k, 0.0))
        c.stroke(s(rudder[3:5]), mix(accent, (0, 0, 0), 0.38), 0.8)
        c.stroke(s(fin), mix(accent, (0, 0, 0), 0.42), closed=True)
    roof = -0.108 if high else -0.098
    w0 = 0.7 if high else 0.66  # where the windscreen meets the roof
    body = bezier((0.0, -0.028), (0.15, -0.032), (0.3, -0.04), (0.41, -0.054), 10)
    body += bezier((0.41, -0.054), (0.45, -0.06), (0.47, roof), (0.52, roof), 6)[1:]
    body += bezier((w0, roof), (0.74, roof + 0.016), (0.775, -0.062), (0.81, -0.05), 8)
    body += bezier((0.81, -0.05), (0.9, -0.048), (0.95, -0.044), (0.958, -0.032), 6)[1:]
    body += bezier((0.958, 0.036), (0.95, 0.052), (0.86, 0.062), (0.78, 0.066), 6)
    body += bezier((0.62, 0.068), (0.44, 0.066), (0.26, 0.004), (0.0, -0.012), 12)
    # undercarriage behind the body: legs, then wheels
    ground = 0.142 if high else 0.13
    for x, top, r in ((0.61, 0.06, 0.027), (0.885, 0.05, 0.022)):
        main = x < 0.7  # noqa: PLR2004
        foot = (x - 0.014 if main else x + 0.004, ground - r)
        _tube(c, s([(x + (0.02 if main else -0.008), top), foot]), 2.0)
        cx, cy = foot[0] * k, foot[1] * k
        c.ellipse(cx, cy, r * k, r * k, INK if paper else TYRE)
        if px >= DETAIL_PX:
            c.ellipse(cx, cy, r * k * 0.42, r * k * 0.42, PAPER if paper else (176, 182, 192))
    part(c, s(body), SKIN, span=(-0.11 * k, 0.075 * k))
    part(
        c, s([(0.14, -0.024), (0.02, -0.03), (-0.004, -0.027), (0.0, -0.019), (0.13, -0.012)]), WING
    )
    # glazing: windscreen, two side windows, a rear quarter light
    sill = -0.052
    _glass(
        c,
        s(
            [
                (w0 + 0.008, roof + 0.011),
                (0.782, sill - 0.006),
                (0.715, sill),
                (w0, sill),
                (w0, roof + 0.011),
            ]
        ),
    )
    _glass(
        c,
        s(
            [
                (w0 - 0.09, roof + 0.011),
                (w0 - 0.012, roof + 0.011),
                (w0 - 0.012, sill),
                (w0 - 0.09, sill),
            ]
        ),
    )
    _glass(
        c,
        s(
            [
                (w0 - 0.2, roof + 0.03),
                (w0 - 0.17, roof + 0.012),
                (w0 - 0.102, roof + 0.011),
                (w0 - 0.102, sill),
                (w0 - 0.21, sill),
            ]
        ),
    )
    if px >= DETAIL_PX:
        line = INK if paper else PANEL
        c.stroke(s([(w0 - 0.096, roof + 0.004), (w0 - 0.096, 0.06)]), line, 0.8)
        c.stroke(s([(w0 + 0.002, sill + 0.002), (w0 + 0.006, 0.062)]), line, 0.8)
        c.stroke(s([(0.812, -0.049), (0.806, 0.064)]), line, 0.8)  # the cowl joint
    if high:  # an aerofoil on the roof, the tip a little above the root; one strut
        _tube(c, s([(0.62, roof), (0.632, 0.05)]), 2.0)
        wing = bezier(
            (0.712, roof - 0.006),
            (0.712, roof - 0.022),
            (0.66, roof - 0.034),
            (0.6, roof - 0.032),
            8,
        )
        wing += bezier(
            (0.6, roof - 0.032), (0.55, roof - 0.03), (0.52, roof - 0.02), (0.492, roof - 0.01), 6
        )[1:]
        wing += [(0.5, roof - 0.002), (0.69, roof + 0.002)]
    else:  # the underside of a wing with dihedral: root chord on the belly, tip above it
        wing = [
            (0.73, 0.056),
            (0.72, 0.034),
            (0.555, 0.034),
            (0.53, 0.062),
            (0.6, 0.074),
            (0.69, 0.068),
        ]
    part(c, s(wing), WING)
    if not paper and px >= DETAIL_PX:
        edge = wing[:9] if high else wing[:2]
        c.stroke(s(edge), (228, 232, 238), 0.9)
    propeller(c, (0.972 * k, 0.002 * k), 0.115 * k)
    spinner = bezier((0.955, -0.028), (0.98, -0.026), (1.0, -0.01), (1.0, 0.002), 6)
    spinner += bezier((1.0, 0.002), (1.0, 0.014), (0.98, 0.03), (0.955, 0.032), 6)[1:]
    part(c, s(spinner), ((0.0, (236, 239, 243)), (1.0, (150, 157, 169))))
