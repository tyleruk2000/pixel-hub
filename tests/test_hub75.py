"""The HUB75 adapter against a fake ``rgbmatrix`` module: options, frames, errors, colour."""

from __future__ import annotations

import itertools
import sys
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from PIL import Image

from pixelhub.displays.hub75 import DriverError, DriverState, Hub75Display, open_matrix
from pixelhub.displays.hub75 import host as host_module
from pixelhub.displays.hub75.colour import apply_table, channel_table, colour_table
from pixelhub.displays.hub75.driver import build_options, library_version, preflight
from pixelhub.displays.hub75.host import Host, probe_host
from pixelhub.engine import Frame
from pixelhub.settings import ColourCorrection, PanelSettings
from tests import fake_rgbmatrix

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path
    from types import ModuleType

AT = datetime(2026, 11, 28, 21, 0, tzinfo=UTC)
ROOT_HOST = Host(euid=0, sound_module_loaded=False, model="Raspberry Pi Zero 2 W Rev 1.0")
SETTINGS = PanelSettings(enabled=True)  # adafruit-hat, 2 x 64x64


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    module = fake_rgbmatrix.module()
    monkeypatch.setitem(sys.modules, "rgbmatrix", module)
    return module


def frame(width: int, height: int, colour: tuple[int, int, int] = (200, 100, 50)) -> Frame:
    return Frame("clock", width, height, Image.new("RGB", (width, height), colour).tobytes(), AT)


def started(**settings: object) -> fake_rgbmatrix.RGBMatrix:
    open_matrix(SETTINGS.model_copy(update=settings), 80, host=ROOT_HOST)
    return fake_rgbmatrix.RGBMatrix.instances[-1]


# -- starting the driver -----------------------------------------------------------------


def test_options_map_every_setting(fake: object) -> None:
    del fake
    matrix = started(
        hardware_mapping="regular",
        rows=32,
        cols=64,
        chain_length=3,
        parallel=2,
        gpio_slowdown=4,
        panel_type="FM6126A",
        row_address_type=1,
        multiplexing=3,
        pwm_bits=7,
        pwm_lsb_nanoseconds=200,
        led_rgb_sequence="RBG",
        disable_hardware_pulsing=True,
    )
    options = vars(matrix.options)
    assert options == options | {
        "hardware_mapping": "regular",
        "rows": 32,
        "cols": 64,
        "chain_length": 3,
        "parallel": 2,
        "gpio_slowdown": 4,
        "panel_type": "FM6126A",
        "row_address_type": 1,
        "multiplexing": 3,
        "pwm_bits": 7,
        "pwm_lsb_nanoseconds": 200,
        "led_rgb_sequence": "RBG",
        "disable_hardware_pulsing": True,
        "brightness": 80,
        "daemon": 0,
    }
    assert options["drop_privileges"] is False  # PixelHub drops privileges itself


def test_brightness_zero_starts_at_the_driver_minimum(fake: object) -> None:
    del fake
    options = build_options(sys.modules["rgbmatrix"], SETTINGS, 0)
    assert options.brightness == 1
    assert options.panel_type == ""  # left at the driver default when none is chosen


def test_missing_module_is_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "rgbmatrix", None)  # makes the import fail
    with pytest.raises(DriverError) as caught:
        open_matrix(SETTINGS, 100, host=ROOT_HOST)
    assert caught.value.state is DriverState.NOT_INSTALLED
    assert "install.sh --with-matrix" in caught.value.message
    assert library_version() is None


def test_failed_start_reports_the_drivers_own_message(fake: object) -> None:
    del fake
    fake_rgbmatrix.RGBMatrix.fail_with = "Must run as root to be able to access /dev/mem"
    with pytest.raises(DriverError) as caught:
        open_matrix(SETTINGS, 100, host=ROOT_HOST)
    assert caught.value.state is DriverState.ERROR
    assert "Must run as root to be able to access /dev/mem" in caught.value.message
    assert fake_rgbmatrix.NOT_INITIALISED in caught.value.message


@pytest.mark.parametrize("mapping", ["regular", "adafruit-hat-pwm"])
def test_pulse_generator_needs_root_and_no_sound_module(mapping: str) -> None:
    settings = SETTINGS.model_copy(update={"hardware_mapping": mapping})
    with pytest.raises(DriverError, match="needs root"):
        preflight(settings, Host(euid=1000, sound_module_loaded=False, model=""))
    with pytest.raises(DriverError, match="snd_bcm2835"):
        preflight(settings, Host(euid=0, sound_module_loaded=True, model=""))
    # Without hardware pulsing the driver neither needs root for it nor checks sound.
    pulseless = settings.model_copy(update={"disable_hardware_pulsing": True})
    preflight(pulseless, Host(euid=1000, sound_module_loaded=True, model=""))


def test_adafruit_hat_does_not_use_the_pulse_generator() -> None:
    preflight(SETTINGS, Host(euid=1000, sound_module_loaded=True, model=""))


def test_probe_host_reads_proc(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    modules = tmp_path / "modules"
    modules.write_text("snd_bcm2835 24576 0 - Live 0x0\nbrcmfmac 3 0 - Live 0x0\n")
    model = tmp_path / "model"
    model.write_bytes(b"Raspberry Pi 5 Model B Rev 1.0\x00")
    monkeypatch.setattr(host_module, "PROC_MODULES", modules)
    monkeypatch.setattr(host_module, "BOARD_MODEL", model)
    found = probe_host()
    assert found.sound_module_loaded
    assert found.model == "Raspberry Pi 5 Model B Rev 1.0"
    assert found.is_pi5
    monkeypatch.setattr(host_module, "PROC_MODULES", tmp_path / "missing")
    assert not probe_host().sound_module_loaded


# -- pushing frames ----------------------------------------------------------------------


@pytest.fixture
def matrix(fake: object) -> fake_rgbmatrix.RGBMatrix:
    del fake
    return started()


@pytest.fixture
def display(matrix: fake_rgbmatrix.RGBMatrix) -> Iterator[Hub75Display]:
    output = Hub75Display(
        matrix,  # type: ignore[arg-type]
        width=128,
        height=64,
        rotation=0,
        brightness=80,
        colour=ColourCorrection(),
    )
    yield output
    output.close()
    assert output.join()


def wait_shown(matrix: fake_rgbmatrix.RGBMatrix, count: int) -> None:
    for _ in range(400):
        if len(matrix.shown) >= count:
            return
        matrix.swapped.clear()
        matrix.swapped.wait(0.01)
    raise AssertionError(f"only {len(matrix.shown)} of {count} frames shown")


def test_frames_are_pushed_double_buffered_off_the_event_loop_thread(
    display: Hub75Display, matrix: fake_rgbmatrix.RGBMatrix
) -> None:
    display.submit(frame(128, 64))
    wait_shown(matrix, 1)
    assert matrix.calls == ["SetImage", "SwapOnVSync"]
    assert matrix.threads == {"pixelhub-hub75"}
    assert matrix.shown[0].getpixel((0, 0)) == (200, 100, 50)
    assert display.frames_shown == 1


def test_rotation_turns_the_frame_to_the_panel(matrix: fake_rgbmatrix.RGBMatrix) -> None:
    output = Hub75Display(
        matrix,  # type: ignore[arg-type]
        width=128,
        height=64,
        rotation=90,
        brightness=100,
        colour=ColourCorrection(),
    )
    upright = Image.new("RGB", (64, 128))
    upright.putpixel((0, 0), (255, 0, 0))  # top left when upright
    output.submit(Frame("clock", 64, 128, upright.tobytes(), AT))
    wait_shown(matrix, 1)
    output.close()
    assert output.join()
    shown = matrix.shown[0]
    assert shown.size == (128, 64)
    assert shown.getpixel((0, 63)) == (255, 0, 0)  # a 90° clockwise mount: bottom left


def test_brightness_is_set_before_pixels_and_redraws_the_last_frame(
    display: Hub75Display, matrix: fake_rgbmatrix.RGBMatrix
) -> None:
    display.submit(frame(128, 64))
    wait_shown(matrix, 1)
    display.configure(brightness=30)
    wait_shown(matrix, 2)
    assert matrix.brightness == 30
    assert matrix.calls.count("SetImage") == 2
    display.configure(brightness=30)  # unchanged: nothing to do
    display.configure(brightness=0)  # 0 % is a blank panel (the driver accepts 1..100)
    wait_shown(matrix, 3)
    assert matrix.calls[-2:] == ["Clear", "SwapOnVSync"]
    assert matrix.brightness == 30


def test_output_off_blanks_and_on_restores(
    display: Hub75Display, matrix: fake_rgbmatrix.RGBMatrix
) -> None:
    display.submit(frame(128, 64))
    wait_shown(matrix, 1)
    display.configure(showing=False)
    wait_shown(matrix, 2)
    assert matrix.shown[1].getbbox() is None
    display.configure(showing=True)
    wait_shown(matrix, 3)
    assert matrix.shown[2].getpixel((5, 5)) == (200, 100, 50)


def test_close_blanks_the_panel(matrix: fake_rgbmatrix.RGBMatrix) -> None:
    output = Hub75Display(
        matrix,  # type: ignore[arg-type]
        width=128,
        height=64,
        rotation=0,
        brightness=100,
        colour=ColourCorrection(),
    )
    output.submit(frame(128, 64))
    wait_shown(matrix, 1)
    output.close()
    assert output.join()
    assert matrix.calls[-2:] == ["Clear", "SwapOnVSync"]
    assert matrix.shown[-1].getbbox() is None


def test_wrong_size_is_reported_and_cleared_by_a_good_frame(
    display: Hub75Display, matrix: fake_rgbmatrix.RGBMatrix
) -> None:
    errors: list[str | None] = []
    display._on_error = errors.append  # observe the worker's reports
    display.submit(frame(64, 64))
    for _ in range(200):
        if display.error:
            break
        matrix.swapped.wait(0.01)
    assert display.error is not None
    assert "restart PixelHub" in display.error
    display.submit(frame(128, 64))
    wait_shown(matrix, 1)
    assert display.error is None
    assert errors[0] is not None
    assert errors[-1] is None


def test_colour_correction_applies_to_the_panel(
    display: Hub75Display, matrix: fake_rgbmatrix.RGBMatrix
) -> None:
    display.configure(colour=ColourCorrection(red=50, green=100, blue=0))
    display.submit(frame(128, 64, (200, 100, 50)))
    wait_shown(matrix, 1)
    assert matrix.shown[0].getpixel((0, 0)) == (100, 100, 0)


# -- colour lookup table -----------------------------------------------------------------


def test_identity_correction_has_no_table() -> None:
    assert colour_table(ColourCorrection()) is None
    image = Image.new("RGB", (2, 2), (1, 2, 3))
    assert apply_table(image, None) is image


def test_channel_table_gain_and_gamma() -> None:
    assert channel_table(100, 1.0) == list(range(256))
    assert channel_table(0, 1.0) == [0] * 256
    half = channel_table(50, 1.0)
    assert (half[0], half[255], half[128]) == (0, 128, 64)
    gamma = channel_table(100, 2.0)
    assert (gamma[0], gamma[255]) == (0, 255)
    assert gamma[128] == round(255 * (128 / 255) ** 2)
    assert all(a <= b for a, b in itertools.pairwise(gamma))


def test_table_is_per_channel_in_one_pass() -> None:
    table = colour_table(ColourCorrection(red=100, green=50, blue=25, gamma=1.0))
    assert table is not None
    assert len(table) == 768
    out = apply_table(Image.new("RGB", (1, 1), (255, 255, 255)), table)
    assert out.getpixel((0, 0)) == (255, 128, 64)
