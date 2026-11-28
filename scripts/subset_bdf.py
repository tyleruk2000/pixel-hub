"""Reduce an upstream BDF font to the code points PixelHub bundles.

Usage: python scripts/subset_bdf.py SOURCE.bdf DEST.bdf

Glyphs outside ``KEEP`` are dropped and the ``CHARS`` count is rewritten; every
other line (properties, copyright notice, glyph bitmaps) is copied verbatim.
This keeps the wheel small and font loading cheap on a Raspberry Pi Zero 2 W.
"""

from __future__ import annotations

import sys
from pathlib import Path

KEEP: tuple[range, ...] = (
    range(0x0020, 0x007F),  # ASCII
    range(0x00A0, 0x0180),  # Latin-1 supplement, Latin Extended-A
    range(0x2010, 0x2028),  # dashes, quotes, bullets, ellipsis
    range(0x2030, 0x203B),  # per mille, primes, guillemets
    range(0x20AC, 0x20AD),  # euro sign
    range(0x2122, 0x2123),  # trade mark
    range(0x2190, 0x2196),  # arrows
    range(0x2500, 0x25D0),  # box drawing, blocks, geometric shapes
    range(0xFFFD, 0xFFFE),  # replacement character
)


def _keep(codepoint: int) -> bool:
    return any(codepoint in block for block in KEEP)


def subset(source: str) -> str:
    header: list[str] = []
    glyphs: list[list[str]] = []
    current: list[str] | None = None
    for line in source.splitlines():
        if line.startswith("STARTCHAR"):
            current = [line]
        elif current is not None:
            current.append(line)
            if line == "ENDCHAR":
                glyphs.append(current)
                current = None
        elif line != "ENDFONT":
            header.append(line)

    kept = [g for g in glyphs if _keep(_encoding(g))]
    out = [f"CHARS {len(kept)}" if line.startswith("CHARS ") else line for line in header]
    for glyph in kept:
        out.extend(glyph)
    out.append("ENDFONT")
    return "\n".join(out) + "\n"


def _encoding(glyph: list[str]) -> int:
    for line in glyph:
        if line.startswith("ENCODING "):
            return int(line.split()[1])
    raise ValueError(f"glyph without ENCODING: {glyph[0]}")


def main(argv: list[str]) -> int:
    if len(argv) != 2:  # noqa: PLR2004
        sys.stderr.write(__doc__ or "")
        return 2
    source, dest = (Path(arg) for arg in argv)
    dest.write_text(subset(source.read_text(encoding="latin-1")), encoding="latin-1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
