"""Conway's Game of Life on a torus, reseeded deterministically.

Generations follow the clock (``GENERATIONS_PER_SECOND``) in epochs of ``EPOCH``
generations, each starting from a seed hashed from the epoch number, so the board at
any instant is a pure function of the time. If the board dies down or settles into
a still life or blinker, a new pattern is dropped in (also hashed, so still
deterministic). Rows are Python integers and a generation is a few hundred bitwise
operations (a bit-sliced neighbour count), so stepping costs well under a millisecond.
"""

from __future__ import annotations

from PIL import Image

from pixelhub.apps.animations.noise import unit
from pixelhub.render.color import scale
from pixelhub.sdk import RGB, Canvas

GENERATIONS_PER_SECOND = 8
EPOCH = 480
"""Generations between full reseeds (one minute)."""
DENSITY = 0.3
RESCUE_EVERY = 32
"""Generations between checks for a board that has settled."""
R_PENTOMINO = ((1, 0), (2, 0), (0, 1), (1, 1), (1, 2))
GRID = (64, 32)
LIFE_COLORS: tuple[RGB, ...] = ((60, 255, 120), (80, 200, 255), (255, 180, 60), (230, 110, 255))
GHOST = 0.22


def seed(epoch: int, width: int, height: int) -> list[int]:
    return [
        sum(1 << (width - 1 - x) for x in range(width) if unit(epoch, x, y) < DENSITY)
        for y in range(height)
    ]


def step(rows: list[int], width: int) -> list[int]:
    """One generation (B3/S23) with wrap-around edges."""
    mask = (1 << width) - 1
    top = width - 1

    def left(r: int) -> int:
        return ((r << 1) | (r >> top)) & mask

    def right(r: int) -> int:
        return (r >> 1) | ((r & 1) << top)

    out: list[int] = []
    count = len(rows)
    for i, alive in enumerate(rows):
        up, down = rows[i - 1], rows[(i + 1) % count]
        s0 = s1 = s2 = 0
        for n in (
            left(up),
            up,
            right(up),
            left(alive),
            right(alive),
            left(down),
            down,
            right(down),
        ):
            c0 = s0 & n
            s0 ^= n
            c1 = s1 & c0
            s1 ^= c0
            s2 ^= c1
        out.append(s1 & ~s2 & (s0 | alive) & mask)
    return out


def _rescue(rows: list[int], key: tuple[int, int], width: int) -> list[int]:
    """Drop an R-pentomino somewhere hashed from ``key``."""
    ox = int(unit(*key, 1) * (width - 3))
    oy = int(unit(*key, 2) * (len(rows) - 3))
    rows = list(rows)
    for dx, dy in R_PENTOMINO:
        rows[oy + dy] |= 1 << (width - 1 - (ox + dx))
    return rows


class Life:
    """The board for any generation, stepping forward from a cached one when it can."""

    def __init__(self) -> None:
        self._epoch: int | None = None
        self._generation = 0
        self._rows: list[int] = []
        self._previous: list[int] = []
        self._history: list[int] = []

    def board(self, generation: int) -> tuple[list[int], list[int]]:
        """(current rows, previous rows) at an absolute generation number."""
        epoch, local = divmod(generation, EPOCH)
        width, height = GRID
        if epoch != self._epoch or local < self._generation:
            self._epoch, self._generation = epoch, 0
            self._rows = seed(epoch, width, height)
            self._previous = self._rows
            self._history = []
        while self._generation < local:
            self._previous, self._rows = self._rows, step(self._rows, width)
            self._generation += 1
            if self._generation % RESCUE_EVERY == 0:
                self._check(epoch, width)
        return self._rows, self._previous

    def _check(self, epoch: int, width: int) -> None:
        fingerprint = hash(tuple(self._rows))
        population = sum(r.bit_count() for r in self._rows)
        if population < 12 or fingerprint in self._history:  # noqa: PLR2004
            self._rows = _rescue(self._rows, (epoch, self._generation), width)
        self._history = [*self._history[-1:], fingerprint, hash(tuple(step(self._rows, width)))]


def _mask(rows: list[int], width: int, cell: int) -> Image.Image:
    data = b"".join(r.to_bytes(width // 8, "big") for r in rows)
    image = Image.frombytes("1", (width, len(rows)), data)
    return image.resize((width * cell, len(rows) * cell), Image.Resampling.NEAREST)


def draw_life(canvas: Canvas, t: float, life: Life) -> None:
    generation = int(t * GENERATIONS_PER_SECOND)
    rows, previous = life.board(generation)
    width = GRID[0]
    cell = max(1, min(canvas.width // width, canvas.height // GRID[1]))
    color = LIFE_COLORS[(generation // EPOCH) % len(LIFE_COLORS)]
    died = [p & ~r for p, r in zip(previous, rows, strict=True)]
    x = (canvas.width - width * cell) // 2
    y = (canvas.height - GRID[1] * cell) // 2
    canvas.image.paste(scale(color, GHOST), (x, y), _mask(died, width, cell))
    canvas.image.paste(color, (x, y), _mask(rows, width, cell))
