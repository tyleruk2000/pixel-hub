"""The clock's native layouts for high-resolution displays: e-paper and colour screens.

Both use the bundled scalable face. E-paper is black ink on white, crisp 1-bit
glyphs and nothing that changes more than once a minute (each refresh flashes
the panel). Colour is the LED clock's look at high resolution: the configured
colour on black, anti-aliased, with the seconds ticker as a thin bar.
Portrait screens stack hours over minutes.
"""

from __future__ import annotations

from dataclasses import dataclass

from pixelhub.render.color import scale
from pixelhub.sdk import RGB, Align, Canvas

INK: RGB = (0, 0, 0)
PAPER: RGB = (255, 255, 255)
BLACK: RGB = (0, 0, 0)
PORTRAIT_RATIO = 1.2
"""Taller than this (height / width) stacks hours above minutes."""
TIME_WIDTH = 0.86
TIME_HEIGHT = 0.52
DATE_RATIO = 0.22
"""Date size relative to the time's size."""
SUFFIX_RATIO = 0.3
REFERENCE_SIZE = 200
MIN_SIZE = 8
TRACK_DIM = 0.18
DATE_DIM = 0.55


@dataclass(frozen=True, slots=True)
class ClockFace:
    hours: str
    minutes: str
    suffix: str | None
    """AM/PM, or the seconds on colour screens when configured."""
    date: str | None
    second: int
    colon: bool = True


def _fit(text: str, max_width: float, max_cap: float) -> int:
    """The largest semibold size whose ``text`` fits ``max_width`` with caps ≤ ``max_cap``."""
    width = Canvas.scaled_text_width(text, REFERENCE_SIZE, weight="semibold")
    cap = REFERENCE_SIZE * 0.698  # IBM Plex Sans cap height is 698/1000 em
    size = int(min(max_width / max(width, 1), max_cap / cap) * REFERENCE_SIZE)
    return max(MIN_SIZE, size)


def _cap(size: int) -> int:
    return round(size * 0.698)


def draw_eink(canvas: Canvas, face: ClockFace) -> None:
    """Black on white, crisp. Changes only on the minute (no seconds)."""
    canvas.fill(PAPER)
    _draw(canvas, face, time_colour=INK, date_colour=INK, crisp=True, ticker=None)


def draw_colour(
    canvas: Canvas, face: ClockFace, colour: RGB, date_colour: RGB | None, *, ticker: bool
) -> None:
    canvas.fill(BLACK)
    _draw(
        canvas,
        face,
        time_colour=colour,
        date_colour=date_colour or scale(colour, DATE_DIM),
        crisp=False,
        ticker=colour if ticker else None,
    )


def _draw(
    canvas: Canvas,
    face: ClockFace,
    *,
    time_colour: RGB,
    date_colour: RGB,
    crisp: bool,
    ticker: RGB | None,
) -> None:
    w, h = canvas.width, canvas.height
    lines = (
        [face.hours, face.minutes]
        if h > w * PORTRAIT_RATIO
        else [f"{face.hours}{':' if face.colon else ' '}{face.minutes}"]
    )
    widest = max(lines, key=lambda line: Canvas.scaled_text_width(line, 100, weight="semibold"))
    suffix_room = 1 + SUFFIX_RATIO * 1.6 if face.suffix and len(lines) == 1 else 1
    budget = TIME_HEIGHT * h / (len(lines) * 1.25)
    size = _fit(widest, TIME_WIDTH * w / suffix_room, budget)
    date_size = 0
    if face.date:
        wanted = round(size * DATE_RATIO)
        at_100 = Canvas.scaled_text_width(face.date, 100)
        fits = int(TIME_WIDTH * w * 100 / max(1, at_100))  # never wider than the time block
        date_size = max(MIN_SIZE, min(wanted, fits))
    line_gap = round(_cap(size) * 0.3)
    rule_gap = round(_cap(size) * 0.22)
    rule = max(1, round(size / 60))
    block = len(lines) * _cap(size) + (len(lines) - 1) * line_gap
    if ticker is not None or face.date:
        block += rule_gap + (max(2, rule * 2) if ticker is not None else rule)
    if face.date:
        block += rule_gap + _cap(date_size)
    top = (h - block) // 2
    time_width = Canvas.scaled_text_width(widest, size, weight="semibold")
    baseline = top
    for line in lines:
        baseline += _cap(size)
        canvas.scaled_text(
            w // 2,
            baseline,
            line,
            size,
            time_colour,
            weight="semibold",
            align=Align.CENTER,
            crisp=crisp,
        )
        if face.suffix and len(lines) == 1:
            suffix_size = max(MIN_SIZE, round(size * SUFFIX_RATIO))
            canvas.scaled_text(
                w // 2 + time_width // 2 + round(size * 0.08),
                baseline - _cap(size) + _cap(suffix_size),
                face.suffix,
                suffix_size,
                time_colour,
                weight="semibold",
                crisp=crisp,
            )
        baseline += line_gap
    baseline -= line_gap
    left = (w - time_width) // 2
    y = baseline + rule_gap
    if ticker is not None:
        bar = max(2, rule * 2)
        _ticker(canvas, (left, y, time_width, bar), face.second, ticker)
        y += bar
    elif face.date:
        canvas.rect(left, y, time_width, rule, date_colour, filled=True)
        y += rule
    if face.date:
        canvas.scaled_text(
            w // 2,
            y + rule_gap + _cap(date_size),
            face.date,
            date_size,
            date_colour,
            align=Align.CENTER,
            crisp=crisp,
        )


def _ticker(canvas: Canvas, box: tuple[int, int, int, int], second: int, colour: RGB) -> None:
    """The seconds of this minute as a thin bar: elapsed bright, the rest a dim track."""
    x, y, width, height = box
    canvas.rect(x, y, width, height, scale(colour, TRACK_DIM), filled=True)
    elapsed = round(width * (second + 1) / 60)
    canvas.rect(x, y, elapsed, height, colour, filled=True)
