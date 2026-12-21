"""Circuit outlines: simplification, the bundled outline file and drawing.

Outlines are derived from OpenF1 car locations over one timed lap
(``scripts/build_f1_data.py``), simplified with Ramer-Douglas-Peucker and
normalised to 0..1000. Sector boundaries come from the same lap's sector times,
so the three colours are measured, not guessed. Circuit length is not in either
data source and is never shown.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from importlib import resources

from pixelhub.sdk import RGB, Canvas, Rect

Point = tuple[float, float]
SCALE = 1000
"""Normalised outlines span 0..SCALE on their longer side."""


def rdp(points: Sequence[Point], epsilon: float) -> list[Point]:
    """Ramer-Douglas-Peucker: drop points closer than ``epsilon`` to the simplified line.

    Iterative (no recursion limit); the first and last points are always kept.
    """
    if len(points) < 3:  # noqa: PLR2004
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        (x1, y1), (x2, y2) = points[first], points[last]
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        best, index = -1.0, first
        for i in range(first + 1, last):
            px, py = points[i]
            if length == 0:
                distance = math.hypot(px - x1, py - y1)
            else:
                distance = abs(dy * px - dx * py + x2 * y1 - y2 * x1) / length
            if distance > best:
                best, index = distance, i
        if best > epsilon:
            keep[index] = True
            stack += [(first, index), (index, last)]
    return [p for p, kept in zip(points, keep, strict=True) if kept]


@dataclass(frozen=True, slots=True)
class Transform:
    """Raw OpenF1 x/y to outline space: ``((x - x0) * scale, (y0 - y) * scale)``."""

    x0: float
    y0: float
    scale: float

    def apply(self, x: float, y: float) -> Point:
        return (x - self.x0) * self.scale, (self.y0 - y) * self.scale

    @classmethod
    def fit(cls, points: Sequence[Point]) -> Transform:
        """Fit raw points into 0..SCALE (y flipped so north-up data reads naturally)."""
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        span = max(max(xs) - min(xs), max(ys) - min(ys)) or 1.0
        return cls(min(xs), max(ys), SCALE / span)


@dataclass(frozen=True, slots=True)
class Outline:
    circuit_id: str
    """Jolpica ``circuitId``."""
    circuit_key: int
    """OpenF1 ``circuit_key``."""
    name: str
    points: tuple[Point, ...]
    """Closed loop in outline space, starting at the timing line."""
    sectors: tuple[int, int]
    """Indices in ``points`` where sectors 2 and 3 begin."""
    transform: Transform
    source: str
    """Which session and lap the outline came from."""

    @property
    def size(self) -> Point:
        return max(p[0] for p in self.points), max(p[1] for p in self.points)


@cache
def outlines() -> dict[str, Outline]:
    """Bundled outlines by Jolpica circuit id (``apps/f1/data/circuits.json``)."""
    text = resources.files("pixelhub.apps.f1").joinpath("data/circuits.json").read_text()
    raw = json.loads(text)
    return {
        c["circuit_id"]: Outline(
            circuit_id=c["circuit_id"],
            circuit_key=c["circuit_key"],
            name=c["name"],
            points=tuple((float(x), float(y)) for x, y in c["points"]),
            sectors=(c["sectors"][0], c["sectors"][1]),
            transform=Transform(**c["transform"]),
            source=c["source"],
        )
        for c in raw["circuits"]
    }


def outline_for(circuit_id: str | None = None, circuit_key: int | None = None) -> Outline | None:
    for outline in outlines().values():
        if outline.circuit_id == circuit_id or (
            circuit_key is not None and outline.circuit_key == circuit_key
        ):
            return outline
    return None


@dataclass(frozen=True, slots=True)
class Fit:
    """Outline space to pixels inside a rectangle, aspect kept, centred."""

    x: float
    y: float
    scale: float

    @classmethod
    def into(cls, outline: Outline, rect: Rect) -> Fit:
        width, height = outline.size
        scale = min((rect.width - 1) / (width or 1), (rect.height - 1) / (height or 1))
        return cls(
            rect.x + (rect.width - 1 - width * scale) / 2,
            rect.y + (rect.height - 1 - height * scale) / 2,
            scale,
        )

    def pixel(self, point: Point) -> tuple[int, int]:
        return round(self.x + point[0] * self.scale), round(self.y + point[1] * self.scale)


def _line(canvas: Canvas, a: tuple[int, int], b: tuple[int, int], color: RGB) -> None:
    (x0, y0), (x1, y1) = a, b
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err = dx + dy
    while True:
        canvas.pixel(x0, y0, color)
        if (x0, y0) == (x1, y1):
            return
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def draw_outline(canvas: Canvas, outline: Outline, fit: Fit, colors: Sequence[RGB]) -> None:
    """The closed outline; with three colours, one per sector."""
    pts = [fit.pixel(p) for p in outline.points]
    s2, s3 = outline.sectors
    for i in range(len(pts)):
        sector = 0 if i < s2 else 1 if i < s3 else 2
        color = colors[sector] if len(colors) == 3 else colors[0]  # noqa: PLR2004
        _line(canvas, pts[i], pts[(i + 1) % len(pts)], color)
    start = pts[0]
    canvas.pixel(start[0], start[1] - 1, (255, 255, 255))
    canvas.pixel(start[0], start[1] + 1, (255, 255, 255))
