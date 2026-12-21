"""PixelHub's own vector icons for high-resolution pages, drawn with Pillow primitives.

Paper gets bold line art (outlines knocked out of solid shapes, so overlaps stay
clean); colour gets soft filled shapes in a few restrained tints. Every icon is
drawn in a square ``size`` pixels wide with its top-left at (x, y).
"""

from __future__ import annotations

import math
from enum import StrEnum
from typing import TYPE_CHECKING

from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pen, polar

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.render import RGB, Canvas
    from pixelhub.sdk.hires import Style

SUN: RGB = (232, 182, 88)
MOON: RGB = (210, 210, 196)
CLOUD: RGB = (172, 179, 191)
CLOUD_DARK: RGB = (118, 126, 140)
RAIN: RGB = (116, 158, 208)
SNOW: RGB = (214, 222, 234)
BOLT: RGB = (226, 192, 92)


class IconName(StrEnum):
    SUN = "sun"
    MOON = "moon"
    CLOUD = "cloud"
    PARTLY_DAY = "partly-day"
    PARTLY_NIGHT = "partly-night"
    FOG = "fog"
    DRIZZLE = "drizzle"
    RAIN = "rain"
    SNOW = "snow"
    THUNDER = "thunder"
    SUNRISE = "sunrise"
    SUNSET = "sunset"
    WIND = "wind"


class _Icon:
    """Unit-square drawing helpers for one icon in one style."""

    def __init__(self, pen: Pen, x: float, y: float, size: float) -> None:
        self.pen, self.x, self.y, self.s = pen, x, y, size
        self.style = pen.style
        self.stroke = max(1.2, size / 22) if not pen.style.eink else max(1.5, size / 16)

    def p(self, u: float, v: float) -> tuple[float, float]:
        return self.x + u * self.s, self.y + v * self.s

    def sun(self, u: float, v: float, r: float, *, rays: bool = True) -> None:
        cx, cy = self.p(u, v)
        rr = r * self.s
        st = self.style
        if rays:
            for deg in range(0, 360, 45):
                a, b = (
                    polar(cx, cy, rr * 1.5, deg),
                    polar(cx, cy, rr * (1.9 if st.eink else 1.8), deg),
                )
                self.pen.line([a, b], st.text if st.eink else SUN, self.stroke)
        if st.eink:
            self.pen.circle(cx, cy, rr, fill=st.panel, outline=st.text, width=self.stroke)
        else:
            self.pen.circle(cx, cy, rr, fill=SUN)

    def moon(self, u: float, v: float, r: float) -> None:
        cx, cy = self.p(u, v)
        rr = r * self.s
        st = self.style
        self.pen.circle(cx, cy, rr, fill=st.text if st.eink else MOON)
        self.pen.circle(cx + rr * 0.55, cy - rr * 0.35, rr * 0.88, fill=st.panel)

    def cloud(
        self, du: float = 0.0, dv: float = 0.0, k: float = 1.0, *, dark: bool = False
    ) -> None:
        """A cloud in the lower part of the square (optionally shifted and scaled)."""
        circles = ((0.36, 0.58, 0.15), (0.56, 0.5, 0.19), (0.75, 0.6, 0.12))
        base = (0.14, 0.6, 0.9, 0.76)
        st = self.style

        def shapes(grow: float, color: RGB) -> None:
            for u, v, r in circles:
                cx, cy = self.p(du + u * k, dv + v * k)
                self.pen.circle(cx, cy, r * k * self.s + grow, fill=color)
            x0, y0 = self.p(du + base[0] * k, dv + base[1] * k)
            x1, y1 = self.p(du + base[2] * k, dv + base[3] * k)
            rect = Rect(
                round(x0 - grow),
                round(y0 - grow),
                round(x1 - x0 + 2 * grow),
                round(y1 - y0 + 2 * grow),
            )
            self.pen.rect(rect, fill=color, radius=(y1 - y0) / 2 + grow)

        if st.eink:
            shapes(self.stroke, st.text)
            shapes(0.0, st.panel)
        else:
            shapes(0.0, CLOUD_DARK if dark else CLOUD)

    def strokes(self, kind: str, count: int = 3) -> None:
        st = self.style
        for i in range(count):
            u = 0.3 + i * 0.2
            if kind == "rain":
                self.pen.line(
                    [self.p(u + 0.04, 0.82), self.p(u - 0.04, 0.97)],
                    st.text if st.eink else RAIN,
                    self.stroke,
                )
            elif kind == "drizzle":
                cx, cy = self.p(u, 0.9 + (i % 2) * 0.05)
                self.pen.dot(cx, cy, self.stroke * 0.8, st.text if st.eink else RAIN)
            else:  # snow
                cx, cy = self.p(u, 0.9 + (i % 2) * 0.04)
                arm = self.s * 0.05
                ink = st.text if st.eink else SNOW
                for deg in (0, 60, 120):
                    self.pen.line(
                        [polar(cx, cy, arm, deg), polar(cx, cy, arm, deg + 180)],
                        ink,
                        max(1.2, self.stroke * 0.7),
                    )

    def bolt(self) -> None:
        pts = [
            (0.56, 0.7),
            (0.44, 0.88),
            (0.53, 0.88),
            (0.46, 1.0),
            (0.64, 0.82),
            (0.55, 0.82),
            (0.62, 0.7),
        ]
        st = self.style
        self.pen.polygon([self.p(u, v) for u, v in pts], fill=st.text if st.eink else BOLT)

    def bars(self, rows: tuple[tuple[float, float, float], ...]) -> None:
        st = self.style
        for u0, u1, v in rows:
            self.pen.line(
                [self.p(u0, v), self.p(u1, v)], st.text if st.eink else CLOUD, self.stroke
            )

    def horizon(self, *, rising: bool) -> None:
        st = self.style
        ink = st.text if st.eink else SUN
        cx, cy = self.p(0.5, 0.66)
        r = self.s * 0.2
        self.pen.arc(cx, cy, r, 270, 450, color=ink, width=self.stroke * 1.2)
        for deg in (-60, -30, 0, 30, 60):
            self.pen.line(
                [polar(cx, cy, r * 1.4, deg), polar(cx, cy, r * 1.85, deg)], ink, self.stroke
            )
        self.pen.line(
            [self.p(0.08, 0.66), self.p(0.92, 0.66)], st.text if st.eink else st.muted, self.stroke
        )
        tip = 0.74 if rising else 0.94
        tail = 0.94 if rising else 0.74
        self.pen.line(
            [self.p(0.5, tail), self.p(0.5, tip)], st.text if st.eink else st.muted, self.stroke
        )
        d = 0.07 if rising else -0.07
        self.pen.line(
            [self.p(0.42, tip + d), self.p(0.5, tip), self.p(0.58, tip + d)],
            st.text if st.eink else st.muted,
            self.stroke,
        )


def _sun(i: _Icon) -> None:
    i.sun(0.5, 0.5, 0.2)


def _moon(i: _Icon) -> None:
    i.moon(0.46, 0.52, 0.3)


def _cloud(i: _Icon) -> None:
    i.cloud(0.0, -0.12, 1.0)


def _partly_day(i: _Icon) -> None:
    i.sun(0.62, 0.36, 0.15)
    i.cloud(-0.06, 0.0, 0.95)


def _partly_night(i: _Icon) -> None:
    i.moon(0.64, 0.34, 0.2)
    i.cloud(-0.06, 0.0, 0.95)


def _fog(i: _Icon) -> None:
    i.cloud(0.0, -0.2, 0.95)
    i.bars(((0.14, 0.86, 0.74), (0.24, 0.92, 0.86), (0.1, 0.7, 0.98)))


def _with(kind: str) -> Callable[[_Icon], None]:
    def draw(i: _Icon) -> None:
        i.cloud(0.0, -0.18, 1.0, dark=kind != "snow")
        i.strokes(kind)

    return draw


def _thunder(i: _Icon) -> None:
    i.cloud(0.0, -0.2, 1.0, dark=True)
    i.bolt()


def _wind(i: _Icon) -> None:
    st = i.style
    ink = st.text if st.eink else st.muted
    for v, length in ((0.38, 0.62), (0.54, 0.78), (0.7, 0.5)):
        i.pen.line([i.p(0.12, v), i.p(0.12 + length, v)], ink, i.stroke)
        cx, cy = i.p(0.12 + length, v - 0.08)
        i.pen.arc(cx, cy, i.s * 0.08, 90, 270, color=ink, width=i.stroke)


_DRAW: dict[IconName, Callable[[_Icon], None]] = {
    IconName.SUN: _sun,
    IconName.MOON: _moon,
    IconName.CLOUD: _cloud,
    IconName.PARTLY_DAY: _partly_day,
    IconName.PARTLY_NIGHT: _partly_night,
    IconName.FOG: _fog,
    IconName.DRIZZLE: _with("drizzle"),
    IconName.RAIN: _with("rain"),
    IconName.SNOW: _with("snow"),
    IconName.THUNDER: _thunder,
    IconName.SUNRISE: lambda i: i.horizon(rising=True),
    IconName.SUNSET: lambda i: i.horizon(rising=False),
    IconName.WIND: _wind,
}


def draw_icon(canvas: Canvas, style: Style, name: IconName, x: int, y: int, *, size: int) -> None:
    """Draw icon ``name`` in the ``size`` square at (x, y)."""
    pad = max(2, size // 8)
    with Pen(canvas, style, Rect(x - pad, y - pad, size + 2 * pad, size + 2 * pad)) as pen:
        _DRAW[name](_Icon(pen, x, y, size))


def moon_outline(
    centre: tuple[float, float], r: float, lit: float, *, waxing: bool
) -> list[tuple[float, float]]:
    """The lit part of the moon: the bright limb and the terminator (an ellipse)."""
    x, y = centre
    side = 1 if waxing else -1
    bulge = 1 - 2 * lit
    limb = [
        (x + side * r * math.sin(math.radians(t)), y - r * math.cos(math.radians(t)))
        for t in range(0, 181, 10)
    ]
    term = [
        (x + side * bulge * r * math.sin(math.radians(t)), y - r * math.cos(math.radians(t)))
        for t in range(180, -1, -10)
    ]
    return limb + term
