from __future__ import annotations

import pytest

from pixelhub.render import FONT_NAMES, BitmapFont, FontError, load_font

MINI_BDF = """STARTFONT 2.1
FONT -test-mini
SIZE 4 75 75
FONTBOUNDINGBOX 4 6 0 -1
STARTPROPERTIES 2
FONT_ASCENT 5
FONT_DESCENT 1
ENDPROPERTIES
CHARS 3
STARTCHAR question
ENCODING 63
SWIDTH 1000 0
DWIDTH 4 0
BBX 4 6 0 -1
BITMAP
00
E0
20
40
00
40
ENDCHAR
STARTCHAR A
ENCODING 65
SWIDTH 1000 0
DWIDTH 4 0
BBX 4 6 0 -1
BITMAP
00
40
A0
E0
A0
00
ENDCHAR
STARTCHAR space
ENCODING 32
SWIDTH 1000 0
DWIDTH 3 0
BBX 0 0 0 0
BITMAP
ENDCHAR
ENDFONT
"""


def test_parse_trims_glyphs_to_ink() -> None:
    font = BitmapFont.parse(MINI_BDF, "mini")
    assert (font.ascent, font.descent, font.line_height) == (5, 1, 6)
    glyph = font.glyph("A")
    # Ink occupies columns 0-2, rows 1-4 of the 4x6 cell (BDF rows top-down).
    assert (glyph.width, glyph.height, glyph.x_offset, glyph.y_offset) == (3, 4, 0, 0)
    assert glyph.advance == 4
    assert font.glyph(" ").bitmap is None


def test_missing_glyph_falls_back_to_question_mark() -> None:
    font = BitmapFont.parse(MINI_BDF, "mini")
    assert "Z" not in font
    assert font.glyph("Z") == font.glyph("?")


def test_text_width_and_ink_box() -> None:
    font = BitmapFont.parse(MINI_BDF, "mini")
    assert font.text_width("") == 0
    assert font.text_width("A A") == 11
    assert font.text_width("AA", scale=2, spacing=1) == 17
    box = font.ink_box("A A")
    assert box is not None
    assert (box.left, box.top, box.right, box.bottom) == (0, 1, 10, 5)
    assert (box.width, box.height) == (10, 4)
    assert font.ink_box(" ") is None


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("nonsense", "missing STARTFONT"),
        ("STARTFONT 2.1\nENDFONT\n", "FONT_ASCENT"),
        (MINI_BDF.replace("DWIDTH 4 0\nBBX 4 6 0 -1\nBITMAP\n00\nE0", "BITMAP\n00\nE0"), "lacks"),
        (MINI_BDF.replace("BBX 4 6 0 -1\nBITMAP\n00\n40", "BBX 4 6 0 -1\nBITMAP\nZZ\n40"), "hex"),
        (MINI_BDF.replace("A0\n00\nENDCHAR", "A0\nENDCHAR", 1), "ENDCHAR"),
        (
            MINI_BDF.replace("ENCODING 63", "ENCODING 66").replace("ENCODING 32", "ENCODING 67"),
            "fallback",
        ),
    ],
)
def test_parse_errors(source: str, message: str) -> None:
    with pytest.raises(FontError, match=message):
        BitmapFont.parse(source, "bad")


@pytest.mark.parametrize("name", FONT_NAMES)
def test_bundled_fonts_cover_ascii(name: str) -> None:
    font = load_font(name)
    assert all(chr(c) in font for c in range(0x20, 0x7F))
    assert load_font(name) is font  # cached


def test_unknown_font() -> None:
    with pytest.raises(KeyError, match="bundled fonts"):
        load_font("comic-sans")
