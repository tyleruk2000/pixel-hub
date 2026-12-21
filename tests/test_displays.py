from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from PIL import Image

from pixelhub.displays import DisplayAdapter, HeadlessDisplay, VirtualDisplay
from pixelhub.engine import Frame
from tests.fakes import T0

if TYPE_CHECKING:
    from pathlib import Path


def frame(width: int = 2, height: int = 1, value: int = 7) -> Frame:
    return Frame("test", width, height, bytes([value]) * (width * height * 3), T0)


def test_adapters_satisfy_protocol(tmp_path: Path) -> None:
    adapters: list[DisplayAdapter] = [
        VirtualDisplay(2, 1),
        HeadlessDisplay(tmp_path / "x.png", 2, 1),
    ]
    assert [(a.width, a.height) for a in adapters] == [(2, 1), (2, 1)]


def test_headless_writes_png_atomically(tmp_path: Path) -> None:
    out = tmp_path / "frame.png"
    display = HeadlessDisplay(out, 2, 1)
    display.submit(frame(value=9))
    display.submit(frame(value=10))
    display.close()
    assert display.frames_written == 2
    with Image.open(out) as image:
        assert image.size == (2, 1)
        assert image.convert("RGB").getpixel((1, 0)) == (10, 10, 10)
    assert [p.name for p in tmp_path.iterdir()] == ["frame.png"]  # no temp files left


def test_headless_rejects_wrong_geometry(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="display is 4x4"):
        HeadlessDisplay(tmp_path / "x.png", 4, 4).submit(frame())


async def test_virtual_display_yields_newest_frame_until_closed() -> None:
    display = VirtualDisplay(2, 1)
    display.submit(frame(value=1))
    display.submit(frame(value=2))
    frames = display.frames()
    assert (await anext(frames)).data[0] == 2
    assert display.dropped == 1
    display.close()
    with pytest.raises(StopAsyncIteration):
        await anext(frames)
