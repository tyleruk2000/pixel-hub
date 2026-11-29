"""Render profiles: how to draw for a class of display (docs/universal-displays.md)."""

from __future__ import annotations

from enum import StrEnum


class RenderProfile(StrEnum):
    """Chosen by the server from a display's capabilities; apps read ``ctx.profile``.

    An app lists the profiles it has a native layout for in ``manifest.profiles``.
    For any other profile the server renders its ``matrix`` layout and scales it
    (integer factor, centred; turned into black ink on white paper for e-paper).
    """

    MATRIX = "matrix"
    """Bitmap fonts, pixel-exact, mostly black: LED matrices, small OLEDs, the browser matrix."""
    EINK = "eink"
    """Black on white, large crisp type, static: e-paper refreshes slowly and ghosts."""
    COLOUR = "colour"
    """High-resolution colour screens (LCD, AMOLED): scalable, anti-aliased type."""
