"""A minimal BDF (Glyph Bitmap Distribution Format 2.1) parser and bitmap font."""

from __future__ import annotations

from dataclasses import dataclass

from pixelhub.render.bitmap import Bitmap


class FontError(ValueError):
    """A BDF file could not be parsed."""


@dataclass(frozen=True, slots=True)
class Glyph:
    """One glyph; offsets follow BDF conventions (y grows upwards from the baseline)."""

    advance: int
    width: int
    height: int
    x_offset: int
    y_offset: int
    bitmap: Bitmap | None  # None for glyphs without ink (e.g. space)


@dataclass(frozen=True, slots=True)
class Box:
    """Pixel rectangle; ``right`` and ``bottom`` are exclusive."""

    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top


class BitmapFont:
    """A parsed BDF font. Text is laid out on a line box ``ascent + descent`` tall.

    Missing characters fall back to the font's ``DEFAULT_CHAR``, U+FFFD or ``?``.
    """

    def __init__(
        self, name: str, ascent: int, descent: int, glyphs: dict[int, Glyph], default: int
    ) -> None:
        if default not in glyphs:
            raise FontError(f"{name}: no fallback glyph")
        self.name = name
        self.ascent = ascent
        self.descent = descent
        self._glyphs = glyphs
        self._default = glyphs[default]

    @property
    def line_height(self) -> int:
        return self.ascent + self.descent

    def __contains__(self, char: str) -> bool:
        return ord(char) in self._glyphs

    def glyph(self, char: str) -> Glyph:
        return self._glyphs.get(ord(char), self._default)

    def text_width(self, text: str, scale: int = 1, spacing: int = 0) -> int:
        """Advance width of ``text`` in pixels, including ``spacing`` between glyphs."""
        if not text:
            return 0
        advance = sum(self.glyph(ch).advance for ch in text) * scale
        return advance + spacing * (len(text) - 1)

    def ink_box(self, text: str, scale: int = 1, spacing: int = 0) -> Box | None:
        """Bounding box of lit pixels relative to the line box's top-left, or None."""
        left = top = right = bottom = 0
        found = False
        pen = 0
        for ch in text:
            glyph = self.glyph(ch)
            if glyph.bitmap is not None:
                g_left = pen + glyph.x_offset * scale
                g_top = (self.ascent - glyph.y_offset - glyph.height) * scale
                g_right = g_left + glyph.width * scale
                g_bottom = g_top + glyph.height * scale
                if found:
                    left, top = min(left, g_left), min(top, g_top)
                    right, bottom = max(right, g_right), max(bottom, g_bottom)
                else:
                    left, top, right, bottom = g_left, g_top, g_right, g_bottom
                    found = True
            pen += glyph.advance * scale + spacing
        return Box(left, top, right, bottom) if found else None

    @classmethod
    def parse(cls, source: str, name: str) -> BitmapFont:
        return _Parser(source, name).parse()


class _Parser:
    def __init__(self, source: str, name: str) -> None:
        self._lines = source.splitlines()
        self._name = name
        self._pos = 0

    def _fail(self, message: str) -> FontError:
        return FontError(f"{self._name}:{self._pos}: {message}")

    def parse(self) -> BitmapFont:
        props: dict[str, str] = {}
        glyphs: dict[int, Glyph] = {}
        if not self._lines or not self._lines[0].startswith("STARTFONT"):
            raise self._fail("not a BDF file (missing STARTFONT)")
        while self._pos < len(self._lines):
            line = self._lines[self._pos]
            self._pos += 1
            key, _, rest = line.partition(" ")
            if key == "STARTCHAR":
                encoding, glyph = self._glyph()
                if encoding >= 0:
                    glyphs[encoding] = glyph
            elif key in {"FONT_ASCENT", "FONT_DESCENT", "DEFAULT_CHAR"}:
                props[key] = rest.strip()
        try:
            ascent = int(props["FONT_ASCENT"])
            descent = int(props["FONT_DESCENT"])
        except (KeyError, ValueError) as exc:
            raise FontError(f"{self._name}: missing or invalid FONT_ASCENT/FONT_DESCENT") from exc
        return BitmapFont(self._name, ascent, descent, glyphs, self._default(props, glyphs))

    @staticmethod
    def _default(props: dict[str, str], glyphs: dict[int, Glyph]) -> int:
        candidates = [0xFFFD, ord("?"), ord(" ")]
        if "DEFAULT_CHAR" in props:
            candidates.insert(0, int(props["DEFAULT_CHAR"]))
        return next((c for c in candidates if c in glyphs), -1)

    def _glyph(self) -> tuple[int, Glyph]:
        encoding: int | None = None
        advance: int | None = None
        bbx: tuple[int, int, int, int] | None = None
        while self._pos < len(self._lines):
            line = self._lines[self._pos]
            self._pos += 1
            key, _, rest = line.partition(" ")
            fields = rest.split()
            try:
                if key == "ENCODING":
                    encoding = int(fields[0])
                elif key == "DWIDTH":
                    advance = int(fields[0])
                elif key == "BBX":
                    w, h, x, y = (int(f) for f in fields[:4])
                    bbx = (w, h, x, y)
                elif key == "BITMAP":
                    break
            except (IndexError, ValueError) as exc:
                raise self._fail(f"malformed {key}") from exc
        if encoding is None or advance is None or bbx is None:
            raise self._fail("glyph lacks ENCODING, DWIDTH or BBX before BITMAP")
        width, height, x_offset, y_offset = bbx
        stride = (width + 7) // 8
        rows = self._lines[self._pos : self._pos + height]
        self._pos += height
        if (
            len(rows) != height
            or self._pos >= len(self._lines)
            or self._lines[self._pos] != "ENDCHAR"
        ):
            raise self._fail(f"glyph {encoding}: expected {height} bitmap rows then ENDCHAR")
        self._pos += 1
        if width <= 0 or height <= 0:
            return encoding, Glyph(advance, 0, 0, x_offset, y_offset, None)
        try:
            data = b"".join(
                bytes.fromhex(row.strip()[: stride * 2].ljust(stride * 2, "0")) for row in rows
            )
        except ValueError as exc:
            raise self._fail(f"glyph {encoding}: invalid hex bitmap") from exc
        # Trim blank rows/columns so glyph boxes are ink boxes (misc-fixed pads every glyph
        # to the full cell), which makes ink measurement exact and masks smaller.
        mask = Bitmap.from_packed_rows(width, height, data).mask()
        ink = mask.getbbox()
        if ink is None:
            return encoding, Glyph(advance, 0, 0, x_offset, y_offset, None)
        left, top, right, bottom = ink
        return encoding, Glyph(
            advance=advance,
            width=right - left,
            height=bottom - top,
            x_offset=x_offset + left,
            y_offset=y_offset + (height - bottom),
            bitmap=Bitmap(mask.crop(ink)),
        )
