"""A stand-in for the ``rgbmatrix`` extension module (hzeller/rpi-rgb-led-matrix bindings).

It mirrors the binding's surface that PixelHub uses, including two upstream
behaviours worth testing against: a failed C++ factory leaves a matrix whose
``SetImage`` raises (instead of the constructor raising), and brightness is
applied when pixels are set, not when the frame is swapped.
"""

from __future__ import annotations

import os
import threading
import types
from typing import Any

from PIL import Image

NOT_INITIALISED = "Canvas was destroyed or not initialized, you cannot use this object anymore"


class RGBMatrixOptions:
    def __init__(self) -> None:
        self.hardware_mapping = "regular"
        self.rows = 32
        self.cols = 32
        self.chain_length = 1
        self.parallel = 1
        self.brightness = 100
        self.drop_privileges = 1
        self.daemon = 0
        self.panel_type = ""


class FrameCanvas:
    def __init__(self, matrix: RGBMatrix) -> None:
        self._matrix = matrix
        self.image: Image.Image | None = None
        self.brightness_when_set: int | None = None

    def SetImage(self, image: Image.Image) -> None:  # noqa: N802 - upstream name
        self._matrix.check()
        if image.mode != "RGB":
            raise ValueError("Currently, only RGB mode is supported for SetImage()")
        self.image = image.copy()
        self.brightness_when_set = self._matrix.brightness
        self._matrix.calls.append("SetImage")

    def Clear(self) -> None:  # noqa: N802 - upstream name
        self.image = Image.new("RGB", (self._matrix.width, self._matrix.height))
        self._matrix.calls.append("Clear")


class RGBMatrix:
    instances: list[RGBMatrix] = []  # noqa: RUF012 - test registry
    fail_with: str | None = None
    """Simulates CreateMatrixFromOptions returning NULL, printing this to stderr."""

    def __init__(self, options: RGBMatrixOptions) -> None:
        self.options = options
        self.width = options.cols * options.chain_length
        self.height = options.rows * options.parallel
        self.brightness = options.brightness
        self.calls: list[str] = []
        self.shown: list[Image.Image] = []
        self.threads: set[str] = set()
        self.swapped = threading.Event()
        self._null = False
        if RGBMatrix.fail_with is not None:
            os.write(2, f"{RGBMatrix.fail_with}\n".encode())  # C fprintf(stderr): fd 2
            self._null = True
        RGBMatrix.instances.append(self)

    def check(self) -> None:
        if self._null:
            raise Exception(NOT_INITIALISED)  # noqa: TRY002 - the binding raises plain Exception

    def CreateFrameCanvas(self) -> FrameCanvas:  # noqa: N802 - upstream name
        self.check()
        return FrameCanvas(self)

    def SetImage(self, image: Image.Image) -> None:  # noqa: N802 - upstream name
        self.check()

    def SwapOnVSync(self, canvas: FrameCanvas) -> FrameCanvas:  # noqa: N802 - upstream name
        self.check()
        self.threads.add(threading.current_thread().name)
        self.calls.append("SwapOnVSync")
        assert canvas.image is not None
        self.shown.append(canvas.image)
        self.swapped.set()
        return FrameCanvas(self)

    def Clear(self) -> None:  # noqa: N802 - upstream name
        self.calls.append("matrix.Clear")


def module() -> types.ModuleType:
    """A fresh ``rgbmatrix`` module object with no instances."""
    fake = types.ModuleType("rgbmatrix")
    RGBMatrix.instances = []
    RGBMatrix.fail_with = None
    attrs: dict[str, Any] = {"RGBMatrix": RGBMatrix, "RGBMatrixOptions": RGBMatrixOptions}
    for name, value in attrs.items():
        setattr(fake, name, value)
    return fake
