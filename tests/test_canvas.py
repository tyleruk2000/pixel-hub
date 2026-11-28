from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from pixelhub.render import FONT_NAMES, Align, Bitmap, Canvas, load_font
from pixelhub.render.color import AMBER, BLACK, GREEN, RED, WHITE
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path


def lit(canvas: Canvas) -> set[tuple[int, int]]:
    return {
        (x, y)
        for y in range(canvas.height)
        for x in range(canvas.width)
        if canvas.get_pixel(x, y) != BLACK
    }


def test_new_canvas_is_black_and_serialises_rgb888() -> None:
    canvas = Canvas(4, 3)
    assert canvas.to_bytes() == bytes(4 * 3 * 3)
    canvas.pixel(1, 0, (1, 2, 3))
    assert canvas.to_bytes()[3:6] == bytes([1, 2, 3])


@pytest.mark.parametrize(("w", "h"), [(0, 5), (5, 0), (-1, 1)])
def test_invalid_size(w: int, h: int) -> None:
    with pytest.raises(ValueError, match="positive"):
        Canvas(w, h)


def test_primitives_are_exact_and_clipped() -> None:
    canvas = Canvas(8, 6)
    canvas.pixel(-1, 0, RED)
    canvas.pixel(8, 0, RED)
    assert lit(canvas) == set()
    canvas.hline(6, 1, 5, RED)
    canvas.vline(0, 4, 10, GREEN)
    assert lit(canvas) == {(6, 1), (7, 1), (0, 4), (0, 5)}
    canvas.hline(0, 0, 0, RED)
    assert (0, 0) not in lit(canvas)


def test_rect_outline_and_fill() -> None:
    canvas = Canvas(6, 6)
    canvas.rect(1, 1, 4, 3, WHITE)
    assert lit(canvas) == {
        (1, 1), (2, 1), (3, 1), (4, 1),
        (1, 2), (4, 2),
        (1, 3), (2, 3), (3, 3), (4, 3),
    }  # fmt: skip
    canvas.fill(BLACK)
    canvas.rect(2, 2, 2, 2, RED, filled=True)
    assert lit(canvas) == {(2, 2), (3, 2), (2, 3), (3, 3)}
    canvas.rect(0, 0, 0, 3, RED, filled=True)
    assert len(lit(canvas)) == 4


def test_blit_scales_with_exact_blocks() -> None:
    icon = Bitmap.from_rows(["#.", ".#"])
    canvas = Canvas(6, 6)
    canvas.blit(icon, 1, 1, AMBER, scale=2)
    assert lit(canvas) == {(1, 1), (2, 1), (1, 2), (2, 2), (3, 3), (4, 3), (3, 4), (4, 4)}
    assert canvas.get_pixel(1, 1) == AMBER
    canvas.blit(icon, -1, -1, RED)  # partially off-canvas
    assert canvas.get_pixel(0, 0) == RED


def test_bitmap_validation() -> None:
    with pytest.raises(ValueError, match="same length"):
        Bitmap.from_rows(["##", "#"])
    with pytest.raises(ValueError, match="non-empty"):
        Bitmap.from_rows([])
    with pytest.raises(ValueError, match="bytes"):
        Bitmap.from_packed_rows(9, 2, b"\x00\x00")
    with pytest.raises(ValueError, match="scale"):
        Bitmap.from_rows(["#"]).mask(0)


def test_text_alignment() -> None:
    font = load_font("5x8")
    width = font.text_width("Hi")
    for align, anchor, left in [
        (Align.LEFT, 10, 10),
        (Align.CENTER, 20, 20 - width // 2),
        (Align.RIGHT, 30, 30 - width),
    ]:
        canvas = Canvas(40, 10)
        assert canvas.text(anchor, 0, "Hi", font, WHITE, align=align) == width
        expected = Canvas(40, 10)
        expected.text(left, 0, "Hi", font, WHITE)
        assert canvas.to_bytes() == expected.to_bytes()


def test_text_scale_doubles_every_pixel() -> None:
    font = load_font("4x6")
    small, big = Canvas(8, 6), Canvas(16, 12)
    small.text(0, 0, "8", font, WHITE)
    big.text(0, 0, "8", font, WHITE, scale=2)
    assert lit(big) == {
        (2 * x + dx, 2 * y + dy) for x, y in lit(small) for dx in (0, 1) for dy in (0, 1)
    }


def test_text_ink_box_matches_drawn_pixels() -> None:
    font = load_font("6x10")
    canvas = Canvas(60, 12)
    canvas.text(3, 1, "Ag:", font, WHITE, spacing=1)
    box = font.ink_box("Ag:", spacing=1)
    assert box is not None
    xs = [x for x, _ in lit(canvas)]
    ys = [y for _, y in lit(canvas)]
    assert (min(xs), min(ys), max(xs) + 1, max(ys) + 1) == (
        3 + box.left,
        1 + box.top,
        3 + box.right,
        1 + box.bottom,
    )


def test_font_specimen_golden(tmp_path: Path) -> None:
    canvas = Canvas(200, 100)
    y = 0
    for name in FONT_NAMES:
        font = load_font(name)
        canvas.text(0, y, f"{name} 09:41 AaQgjy", font, AMBER)
        y += font.line_height
    canvas.text(198, 83, "x2", load_font("5x8"), GREEN, align=Align.RIGHT, scale=2)
    assert_golden(canvas.image, "font_specimen", tmp_path)
