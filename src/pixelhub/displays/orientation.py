"""Panel mounting orientation.

Apps always render upright at the logical size (``DisplaySettings.logical_size``)
and browser emulators show that upright image. An adapter that drives a
physically rotated panel turns each frame with ``to_panel`` so that it reads
upright once mounted.
"""

from __future__ import annotations

from typing import Final

from PIL import Image

from pixelhub.engine import Frame

_TRANSPOSE: Final = {
    # A panel turned N degrees clockwise needs the image turned N degrees anticlockwise.
    90: Image.Transpose.ROTATE_90,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_270,
}


def to_panel(frame: Frame, rotation: int) -> Frame:
    """``frame`` as the panel mounted at ``rotation`` degrees clockwise must receive it."""
    if rotation == 0:
        return frame
    try:
        transpose = _TRANSPOSE[rotation]
    except KeyError:
        raise ValueError(f"rotation must be 0, 90, 180 or 270, got {rotation}") from None
    image = frame.to_image().transpose(transpose)
    return Frame(
        frame.app_id, image.width, image.height, image.tobytes(), frame.rendered_at, frame.error
    )
