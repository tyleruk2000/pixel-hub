"""Shared helpers for the radio app tests (APRS, Meshtastic, MeshCore)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pixelhub.devices.encode import decode_pixels, encode_pixels

if TYPE_CHECKING:
    from PIL import Image


def assert_paper(image: Image.Image) -> None:
    """Black ink on white only: the MONO1 encoder has nothing to threshold away."""
    mono = decode_pixels(encode_pixels(image, "MONO1"), "MONO1", image.width, image.height)
    assert mono.convert("RGB").tobytes() == image.convert("RGB").tobytes()
