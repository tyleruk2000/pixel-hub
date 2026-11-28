"""1-bit masks used for glyphs and icons."""

from __future__ import annotations

from collections.abc import Sequence

from PIL import Image


class Bitmap:
    """An immutable 1-bit mask; set bits are drawn, clear bits are transparent.

    Scaled copies are produced with nearest-neighbour sampling, so every source
    pixel becomes an exact ``scale`` x ``scale`` block.
    """

    __slots__ = ("_masks", "height", "width")

    def __init__(self, mask: Image.Image) -> None:
        if mask.mode != "1":
            raise ValueError(f"bitmap mask must be mode '1', got {mask.mode!r}")
        self.width, self.height = mask.size
        self._masks: dict[int, Image.Image] = {1: mask}

    @classmethod
    def from_packed_rows(cls, width: int, height: int, data: bytes) -> Bitmap:
        """Build from rows packed MSB-first, each padded to whole bytes (BDF layout)."""
        stride = (width + 7) // 8
        if len(data) != stride * height:
            raise ValueError(
                f"expected {stride * height} bytes for {width}x{height}, got {len(data)}"
            )
        return cls(Image.frombytes("1", (width, height), data))

    @classmethod
    def from_rows(cls, rows: Sequence[str], on: str = "#") -> Bitmap:
        """Build from equal-length strings, e.g. ``[".#.", "###"]``."""
        if not rows or not rows[0]:
            raise ValueError("bitmap needs at least one non-empty row")
        width = len(rows[0])
        if any(len(row) != width for row in rows):
            raise ValueError("bitmap rows must all have the same length")
        mask = Image.new("1", (width, len(rows)), 0)
        mask.putdata([1 if ch == on else 0 for row in rows for ch in row])
        return cls(mask)

    def mask(self, scale: int = 1) -> Image.Image:
        """The Pillow mask at an integer ``scale`` (cached)."""
        if scale < 1:
            raise ValueError(f"scale must be >= 1, got {scale}")
        cached = self._masks.get(scale)
        if cached is None:
            cached = self._masks[1].resize(
                (self.width * scale, self.height * scale), Image.Resampling.NEAREST
            )
            self._masks[scale] = cached
        return cached
