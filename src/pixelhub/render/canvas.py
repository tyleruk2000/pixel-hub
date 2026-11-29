"""The drawing surface handed to apps: integer coordinates, no anti-aliasing.

The one exception is ``scaled_text``, for high-resolution render profiles only.
"""

from __future__ import annotations

from enum import StrEnum

from PIL import Image, ImageDraw

from pixelhub.render.bitmap import Bitmap
from pixelhub.render.color import BLACK, RGB
from pixelhub.render.font import BitmapFont
from pixelhub.render.typeface import Weight, scalable_font

_ANCHORS = {"left": "ls", "center": "ms", "right": "rs"}


class Align(StrEnum):
    LEFT = "left"
    CENTER = "center"
    RIGHT = "right"


class Canvas:
    """A ``width`` x ``height`` RGB framebuffer.

    Coordinates are integer pixels with (0, 0) at the top-left. Drawing outside
    the canvas is clipped. Every primitive writes exact colours: there is no
    blending or anti-aliasing, so output is identical on every platform.
    """

    def __init__(self, width: int, height: int, background: RGB = BLACK) -> None:
        if width < 1 or height < 1:
            raise ValueError(f"canvas size must be positive, got {width}x{height}")
        self.width = width
        self.height = height
        self._image = Image.new("RGB", (width, height), background)
        self._draw = ImageDraw.Draw(self._image)

    @property
    def image(self) -> Image.Image:
        """The underlying Pillow image (mode ``RGB``)."""
        return self._image

    def to_bytes(self) -> bytes:
        """The frame as RGB888, row-major, ``width * height * 3`` bytes."""
        return self._image.tobytes()

    def get_pixel(self, x: int, y: int) -> RGB:
        r, g, b = self._image.getpixel((x, y))  # type: ignore[misc]
        return (r, g, b)

    def fill(self, color: RGB) -> None:
        self._image.paste(color, (0, 0, self.width, self.height))

    def pixel(self, x: int, y: int, color: RGB) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            self._image.putpixel((x, y), color)

    def hline(self, x: int, y: int, length: int, color: RGB) -> None:
        """Horizontal line of ``length`` pixels starting at (x, y)."""
        if length > 0:
            self._draw.line([(x, y), (x + length - 1, y)], fill=color)

    def vline(self, x: int, y: int, length: int, color: RGB) -> None:
        """Vertical line of ``length`` pixels starting at (x, y)."""
        if length > 0:
            self._draw.line([(x, y), (x, y + length - 1)], fill=color)

    def rect(
        self, x: int, y: int, width: int, height: int, color: RGB, *, filled: bool = False
    ) -> None:
        """Rectangle with top-left (x, y); outlined unless ``filled``."""
        if width > 0 and height > 0:
            box = (x, y, x + width - 1, y + height - 1)
            if filled:
                self._draw.rectangle(box, fill=color)
            else:
                self._draw.rectangle(box, outline=color)

    def blit(self, bitmap: Bitmap, x: int, y: int, color: RGB, scale: int = 1) -> None:
        """Draw the set bits of ``bitmap`` in ``color`` with its top-left at (x, y)."""
        self._image.paste(color, (x, y), bitmap.mask(scale))

    def text(
        self,
        x: int,
        y: int,
        text: str,
        font: BitmapFont,
        color: RGB,
        *,
        align: Align = Align.LEFT,
        scale: int = 1,
        spacing: int = 0,
    ) -> int:
        """Draw one line of text and return its advance width.

        ``y`` is the top of the line box (``font.line_height * scale`` tall).
        ``x`` is the left edge, centre or right edge according to ``align``.
        ``spacing`` adds pixels between glyphs (not scaled).
        """
        width = font.text_width(text, scale, spacing)
        if align is Align.CENTER:
            x -= width // 2
        elif align is Align.RIGHT:
            x -= width
        baseline = y + font.ascent * scale
        pen = x
        for ch in text:
            glyph = font.glyph(ch)
            if glyph.bitmap is not None:
                top = baseline - (glyph.y_offset + glyph.height) * scale
                self.blit(glyph.bitmap, pen + glyph.x_offset * scale, top, color, scale)
            pen += glyph.advance * scale + spacing
        return width

    def scaled_text(
        self,
        x: int,
        y: int,
        text: str,
        size: int,
        color: RGB,
        *,
        weight: Weight = "regular",
        align: Align = Align.LEFT,
        crisp: bool = False,
    ) -> int:
        """Draw ``text`` in the bundled scalable face and return its advance width.

        For the ``eink`` and ``colour`` render profiles only: matrix layouts use
        bitmap fonts. ``y`` is the baseline; ``size`` the em size in pixels.
        Glyphs are anti-aliased unless ``crisp`` (1-bit, as e-paper needs).
        """
        draw = self._draw
        previous, draw.fontmode = draw.fontmode, "1" if crisp else "L"
        try:
            draw.text(
                (x, y), text, fill=color, font=scalable_font(size, weight), anchor=_ANCHORS[align]
            )
        finally:
            draw.fontmode = previous
        return self.scaled_text_width(text, size, weight=weight)

    @staticmethod
    def scaled_text_width(text: str, size: int, *, weight: Weight = "regular") -> int:
        """Advance width of ``text`` drawn with ``scaled_text``."""
        return round(scalable_font(size, weight).getlength(text))
