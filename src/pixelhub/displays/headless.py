"""Writes frames to a PNG file: golden-image tests and ``pixelhub render``."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from pixelhub.engine import Frame


class HeadlessDisplay:
    """Saves each submitted frame to ``path`` atomically (write to temp, then rename)."""

    def __init__(self, path: Path, width: int, height: int) -> None:
        self.path = path
        self._width = width
        self._height = height
        self.frames_written = 0

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    def submit(self, frame: Frame) -> None:
        if (frame.width, frame.height) != (self._width, self._height):
            raise ValueError(
                f"frame is {frame.width}x{frame.height}, display is {self._width}x{self._height}"
            )
        directory = self.path.parent
        fd, tmp_name = tempfile.mkstemp(prefix=f".{self.path.name}.", suffix=".tmp", dir=directory)
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(frame.to_png())
            tmp.replace(self.path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        self.frames_written += 1

    def close(self) -> None:
        """Nothing to release: each frame is written synchronously."""
