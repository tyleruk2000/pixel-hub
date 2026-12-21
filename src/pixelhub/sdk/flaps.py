"""Split-flap rows, as on a departures board, in both styles.

Each character sits in its own cell with the hinge line across the middle. On
colour screens a changed value flips: every cell runs through the few characters
before its new one, top flap falling, left to right with a small stagger, and
settles within about half a second. The flip is a pure function of when the value
changed and ``ctx.now`` (quantised to 1/15 s), so frames are deterministic; while
``draw`` reports that a row is moving, the app calls ``ctx.request_render()``.
Paper never animates. Cell images are cached, so animation frames are cheap.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

from PIL import Image

from pixelhub.render import Align, Canvas
from pixelhub.sdk.hires import CAP_HEIGHT, Style, draw_text, width_of
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pen, mix

if TYPE_CHECKING:
    from collections.abc import Hashable
    from datetime import datetime

    from pixelhub.render import RGB

ALPHABET = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-:/"
STEP_S = 0.07
"""Seconds per intermediate character."""
STAGGER_S = 0.03
"""Delay between neighbouring cells."""
MAX_STEPS = 4
FRAME_S = 1 / 15
"""Animation time resolution: at most 15 distinct frames a second."""
FLAP_TOP: RGB = (34, 36, 40)
FLAP_BOTTOM: RGB = (24, 26, 29)
FLAP_INK: RGB = (238, 232, 214)


def flip_sequence(old: str, new: str) -> list[str]:
    """The characters a cell shows on its way from ``old`` to ``new`` (``new`` last)."""
    if old == new:
        return []
    a, b = ALPHABET.find(old), ALPHABET.find(new)
    if a < 0 or b < 0:
        return [new]
    distance = (b - a) % len(ALPHABET)
    steps = min(MAX_STEPS, distance)
    return [ALPHABET[(b - k) % len(ALPHABET)] for k in reversed(range(steps))]


@dataclass(slots=True)
class _Field:
    target: str
    previous: str
    changed: datetime | None


@dataclass(frozen=True, slots=True)
class CellFrame:
    """What one cell shows: a settled character, or ``top``/``bottom`` mid-flip."""

    top: str
    bottom: str
    phase: float
    """0 = flap at the top, 1 = flap down; only meaningful while ``top != bottom``."""


def cell_frame(old: str, new: str, elapsed: float) -> tuple[CellFrame, bool]:
    """The frame of a cell ``elapsed`` seconds into its flip, and whether it still moves."""
    seq = flip_sequence(old, new)
    if not seq or elapsed >= len(seq) * STEP_S:
        return CellFrame(new, new, 1.0), False
    if elapsed < 0:
        return CellFrame(old, old, 1.0), True
    index = int(elapsed / STEP_S)
    before = seq[index - 1] if index > 0 else old
    phase = (elapsed - index * STEP_S) / STEP_S
    return CellFrame(seq[index], before, phase), True


class FlapBoard:
    """Remembers what each row showed, to animate changes. Keep one per app."""

    def __init__(self) -> None:
        self._fields: dict[Hashable, _Field] = {}

    def frames(self, key: Hashable, text: str, now: datetime) -> tuple[list[CellFrame], bool]:
        field = self._fields.get(key)
        if field is None:
            self._fields[key] = _Field(text, text, None)
            return [CellFrame(ch, ch, 1.0) for ch in text], False
        if field.target != text:
            field.previous, field.target, field.changed = field.target, text, now
        if field.changed is None:
            return [CellFrame(ch, ch, 1.0) for ch in text], False
        elapsed = (now - field.changed).total_seconds()
        elapsed = int(elapsed / FRAME_S) * FRAME_S
        old = field.previous.ljust(len(text))
        out: list[CellFrame] = []
        moving = False
        for i, ch in enumerate(text):
            frame, still = cell_frame(old[i], ch, elapsed - i * STAGGER_S)
            out.append(frame)
            moving = moving or still
        if not moving:
            field.changed = None
        return out, moving


def cell_size(rect: Rect, cells: int, gap: int) -> tuple[int, int]:
    width = (rect.width - gap * (cells - 1)) // max(1, cells)
    return max(4, width), rect.height


def draw_flaps(
    canvas: Canvas,
    style: Style,
    rect: Rect,
    text: str,
    *,
    cells: int,
    board: FlapBoard | None = None,
    key: Hashable = None,
    now: datetime | None = None,
    gap: int | None = None,
) -> bool:
    """``text`` (upper-cased, padded or cut to ``cells``) as a row of flaps in ``rect``.
    With ``board``, ``key`` and ``now`` on colour screens, changes flip; returns True
    while anything moves."""
    text = text.upper()[:cells].ljust(cells)
    g = gap if gap is not None else max(2, rect.height // 14)
    w, h = cell_size(rect, cells, g)
    animate = board is not None and now is not None and not style.eink
    if animate and board is not None and now is not None:
        frames, moving = board.frames((key, canvas.width, canvas.height, cells), text, now)
    else:
        frames, moving = [CellFrame(ch, ch, 1.0) for ch in text], False
    used = cells * w + (cells - 1) * g
    x = rect.x + (rect.width - used) // 2
    if style.eink:
        _paper_cells(canvas, style, Rect(x, rect.y, w, h), g, text)
        return False
    for frame in frames:
        canvas.image.paste(_cell_image(frame, w, h), (x, rect.y))
        x += w + g
    return moving


def _glyph_size(w: int, h: int) -> int:
    by_height = int(h * 0.56 / CAP_HEIGHT)
    by_width = int(w * 0.82 * 100 / max(1, width_of("W", 100, "semibold")))
    return max(6, min(by_height, by_width))


def _paper_cells(canvas: Canvas, style: Style, cell: Rect, g: int, text: str) -> None:
    x, y, w, h = cell.x, cell.y, cell.width, cell.height
    size = _glyph_size(w, h)
    with Pen(canvas, style, Rect(x, y, (w + g) * len(text), h)) as pen:
        for i in range(len(text)):
            pen.rect(
                Rect(x + i * (w + g), y, w, h), outline=style.text, width=1.5, radius=max(1, w // 8)
            )
    for i, ch in enumerate(text):
        cx = x + i * (w + g)
        notch = max(2, w // 6)  # the hinge as notches: a full line would read as struck out
        canvas.hline(cx, y + h // 2, notch, style.text)
        canvas.hline(cx + w - notch, y + h // 2, notch, style.text)
        if ch.strip():
            draw_text(
                canvas,
                style,
                cx + w // 2,
                y + (h + round(size * CAP_HEIGHT)) // 2,
                ch,
                size=size,
                weight="semibold",
                align=Align.CENTER,
            )


@lru_cache(maxsize=512)
def _settled(ch: str, w: int, h: int) -> Image.Image:
    style = Style.colour()
    cell = Canvas(w, h, (0, 0, 0))
    with Pen(cell, style) as pen:
        pen.rect(Rect(0, 0, w, h // 2), fill=FLAP_TOP, radius=max(1, w // 10))
        pen.rect(Rect(0, h // 2, w, h - h // 2), fill=FLAP_BOTTOM, radius=max(1, w // 10))
    size = _glyph_size(w, h)
    if ch.strip():
        draw_text(
            cell,
            style,
            w // 2,
            (h + round(size * CAP_HEIGHT)) // 2,
            ch,
            size=size,
            color=FLAP_INK,
            weight="semibold",
            align=Align.CENTER,
        )
    cell.hline(0, h // 2, w, (0, 0, 0))
    if h > 30:  # noqa: PLR2004
        cell.hline(0, h // 2 - 1, w, (0, 0, 0))
    return cell.image


@lru_cache(maxsize=1024)
def _cell_image(frame: CellFrame, w: int, h: int) -> Image.Image:
    if frame.top == frame.bottom:
        return _settled(frame.top, w, h)
    new, old = _settled(frame.top, w, h), _settled(frame.bottom, w, h)
    half = h // 2
    out = Image.new("RGB", (w, h))
    out.paste(new.crop((0, 0, w, half)), (0, 0))
    out.paste(old.crop((0, half, w, h)), (0, half))
    if frame.phase < 0.5:  # noqa: PLR2004 - the old top flap folds down towards the hinge
        k = 1 - frame.phase * 2
        flap = old.crop((0, 0, w, half)).resize((w, max(1, round(half * k))))
        shade = Image.new("RGB", flap.size, mix(FLAP_TOP, (0, 0, 0), 0.4 * (1 - k)))
        out.paste(Image.blend(flap, shade, 0.5 * (1 - k)), (0, half - flap.height))
    else:  # the new bottom flap unfolds below it
        k = frame.phase * 2 - 1
        flap = new.crop((0, half, w, h)).resize((w, max(1, round((h - half) * k))))
        out.paste(flap, (0, half))
    return out
