"""Label placement without overlaps, for plots with many annotated points (radar contacts,
map pins). Greedy and deterministic: earlier labels win, each tries a few positions
around its anchor and is dropped if none is free."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from pixelhub.sdk.screen import Rect

# Offsets as fractions of the label size, relative to a box whose top-left is the anchor
# pushed out by ``gap``: right, left, above-right, below-right, above-left, below-left,
# above, below.
_CANDIDATES = (
    (1, -0.5),
    (-1, -0.5),
    (1, -1),
    (1, 0),
    (-1, -1),
    (-1, 0),
    (-0.5, -1),
    (-0.5, 0),
)


@dataclass(frozen=True, slots=True)
class LabelRequest:
    x: float
    """Anchor (the point being labelled)."""
    y: float
    width: int
    height: int


def overlaps(a: Rect, b: Rect) -> bool:
    return a.x < b.right and b.x < a.right and a.y < b.bottom and b.y < a.bottom


def place_labels(
    requests: Sequence[LabelRequest],
    bounds: Rect,
    *,
    gap: int = 4,
    obstacles: Sequence[Rect] = (),
) -> list[Rect | None]:
    """A box for each request (in order of priority) or None where no position is free.

    Positions are tried right, left, then diagonally, above and below; a box must lie
    inside ``bounds`` and overlap neither earlier boxes nor ``obstacles``.
    """
    placed: list[Rect] = []
    out: list[Rect | None] = []
    for r in requests:
        chosen = None
        for fx, fy in _CANDIDATES:
            x = r.x + (gap if fx > 0 else -gap if fx < 0 else 0) + (0 if fx > 0 else fx * r.width)
            y = r.y + (gap if fy == 0 else -gap if fy == -1 else 0) + fy * r.height
            box = Rect(round(x), round(y), r.width, r.height)
            inside = box.x >= bounds.x and box.y >= bounds.y
            inside = inside and box.right <= bounds.right and box.bottom <= bounds.bottom
            if inside and not any(overlaps(box, o) for o in (*placed, *obstacles)):
                chosen = box
                break
        if chosen is not None:
            placed.append(chosen)
        out.append(chosen)
    return out
