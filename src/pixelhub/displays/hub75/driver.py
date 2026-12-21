"""Loading and starting the rpi-rgb-led-matrix driver.

The driver (GPL-2.0-or-later) is an optional, separately installed module:
it is imported here, lazily, and nowhere else. Everything that can stop it
starting is turned into a ``DriverError`` with a message for the web UI, so
the service keeps running with the browser display.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import logging
import os
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Protocol

from PIL import Image

from pixelhub.displays.hub75.host import SOUND_MODULE, Host, probe_host

if TYPE_CHECKING:
    from collections.abc import Iterator
    from types import ModuleType

    from pixelhub.settings import PanelSettings

log = logging.getLogger(__name__)

MODULE = "rgbmatrix"
DISTRIBUTION = "rgbmatrix"
INSTALL_HINT = (
    "Install it on the Pi with `sudo scripts/install.sh --with-matrix` "
    "(see docs/raspberry-pi.md), then restart PixelHub."
)
PULSER_MAPPINGS = frozenset({"regular", "adafruit-hat-pwm"})
"""Mappings whose output-enable line is GPIO18, where the driver uses the PWM pulse generator."""


class DriverState(StrEnum):
    NOT_INSTALLED = "not_installed"
    DISABLED = "disabled"
    RUNNING = "running"
    ERROR = "error"


class DriverError(Exception):
    def __init__(self, state: DriverState, message: str) -> None:
        super().__init__(message)
        self.state = state
        self.message = message


class FrameCanvasLike(Protocol):
    """The parts of ``rgbmatrix.FrameCanvas`` PixelHub uses."""

    def SetImage(self, image: Image.Image) -> None: ...  # noqa: N802 - upstream name

    def Clear(self) -> None: ...  # noqa: N802 - upstream name


class MatrixLike(Protocol):
    """The parts of ``rgbmatrix.RGBMatrix`` PixelHub uses."""

    brightness: int

    def CreateFrameCanvas(self) -> FrameCanvasLike: ...  # noqa: N802 - upstream name

    def SwapOnVSync(self, canvas: FrameCanvasLike) -> FrameCanvasLike: ...  # noqa: N802

    def SetImage(self, image: Image.Image) -> None: ...  # noqa: N802 - upstream name

    def Clear(self) -> None: ...  # noqa: N802 - upstream name


def load_module() -> ModuleType:
    try:
        return importlib.import_module(MODULE)
    except ImportError as exc:
        raise DriverError(
            DriverState.NOT_INSTALLED,
            f"The LED matrix driver (Python module `{MODULE}`) is not installed: {exc}. "
            f"{INSTALL_HINT}",
        ) from exc


def library_version() -> str | None:
    try:
        return importlib.metadata.version(DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError:
        return None


def uses_pulse_generator(settings: PanelSettings) -> bool:
    return settings.hardware_mapping in PULSER_MAPPINGS and not settings.disable_hardware_pulsing


def preflight(settings: PanelSettings, host: Host) -> None:
    """Refuse configurations in which the driver would end the whole process."""
    if not uses_pulse_generator(settings):
        return
    if host.euid != 0:
        raise DriverError(
            DriverState.ERROR,
            f"The {settings.hardware_mapping} mapping uses the Pi's PWM pulse generator, which "
            "needs root when the driver starts. Run PixelHub from its systemd service (it starts "
            "as root and drops to the pixelhub user), or turn on 'Disable hardware pulsing'.",
        )
    if host.sound_module_loaded:
        raise DriverError(
            DriverState.ERROR,
            f"The on-board sound module ({SOUND_MODULE}) is loaded; the driver refuses to run "
            "with it. Set dtparam=audio=off in /boot/firmware/config.txt and blacklist "
            f"{SOUND_MODULE} (scripts/install.sh --disable-audio does both), then reboot. "
            "Or turn on 'Disable hardware pulsing' (more flicker).",
        )


def build_options(module: ModuleType, settings: PanelSettings, brightness: int) -> Any:  # noqa: ANN401 - an rgbmatrix.RGBMatrixOptions
    options = module.RGBMatrixOptions()
    options.hardware_mapping = settings.hardware_mapping
    options.rows = settings.rows
    options.cols = settings.cols
    options.chain_length = settings.chain_length
    options.parallel = settings.parallel
    options.gpio_slowdown = settings.gpio_slowdown
    options.row_address_type = settings.row_address_type
    options.multiplexing = settings.multiplexing
    options.pwm_bits = settings.pwm_bits
    options.pwm_lsb_nanoseconds = settings.pwm_lsb_nanoseconds
    options.led_rgb_sequence = settings.led_rgb_sequence
    options.disable_hardware_pulsing = settings.disable_hardware_pulsing
    if settings.panel_type:
        options.panel_type = settings.panel_type
    # The driver accepts 1..100 only; 0 % is shown by blanking (see Hub75Display).
    options.brightness = max(1, brightness)
    # PixelHub drops privileges itself (pixelhub.privileges): the driver's own drop goes
    # to `daemon`, keeps root's supplementary groups and ignores failures.
    options.drop_privileges = False
    options.daemon = 0
    return options


@dataclass(slots=True)
class _Captured:
    text: str = field(default="")


@contextmanager
def _captured_stderr() -> Iterator[_Captured]:
    """The driver explains failures only on stderr (fd 2); keep the text for the UI."""
    captured = _Captured()
    sys.stderr.flush()
    saved = os.dup(2)
    with tempfile.TemporaryFile(mode="w+b") as sink:
        os.dup2(sink.fileno(), 2)
        try:
            yield captured
        finally:
            sys.stderr.flush()
            os.dup2(saved, 2)
            os.close(saved)
            sink.seek(0)
            captured.text = sink.read().decode(errors="replace").strip()
    if captured.text:
        log.info("LED matrix driver output:\n%s", captured.text)


def _check_created(matrix: MatrixLike) -> None:
    """Raise if construction failed.

    When the C++ factory fails it returns NULL and the binding does not raise;
    most methods would then dereference NULL. ``SetImage`` goes through the
    binding's own NULL check, so a 1x1 black image is a safe probe.
    """
    matrix.SetImage(Image.new("RGB", (1, 1)))


def open_matrix(
    settings: PanelSettings,
    brightness: int,
    *,
    host: Host | None = None,
) -> MatrixLike:
    """Start the driver with ``settings``. Must run before privileges are dropped."""
    module = load_module()
    preflight(settings, host or probe_host())
    options = build_options(module, settings, brightness)
    with _captured_stderr() as captured:
        try:
            matrix: MatrixLike = module.RGBMatrix(options=options)
            _check_created(matrix)
        except Exception as exc:  # noqa: BLE001 - the driver may raise anything; reported
            failure: Exception | None = exc
        else:
            failure = None
    if failure is not None:
        detail = f" Driver output: {captured.text}" if captured.text else ""
        raise DriverError(
            DriverState.ERROR, f"The LED matrix driver did not start: {failure}.{detail}"
        ) from failure
    return matrix
