"""The dashboard tiles' "pushed value" tile: a push key's value, unit, level colour,
progress bar, short list and time to live (goldens at 128x64 and 64x32)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.apps.tiles import TilesApp
from pixelhub.apps.tiles_model import TilesConfig
from pixelhub.integrations.custom.push import PushIn, normalise
from tests.golden import assert_golden
from tests.integrations.tiles_helpers import SourceTester

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 11, 29, 14, 0, 5, tzinfo=UTC)


def pushed(source: str, **extra: Any) -> dict[str, Any]:
    return {"source": {"kind": "custom", "source": source}, "kind": "pushed", **extra}


PAGE = {
    "title": "Pushed",
    "tiles": [
        pushed("solar", label="Solar"),
        pushed("build"),
        pushed("todo", label="To do"),
        pushed("door"),
    ],
}


def doc(**fields: Any) -> object:
    return normalise(PushIn.model_validate(fields), NOW - timedelta(seconds=30))


DATA: dict[str, object] = {
    "custom:solar": doc(value=3.42, unit="kW", level="ok"),
    "custom:build": doc(title="Deploy", value=72, unit="%", progress=72, level="warn"),
    "custom:todo": doc(items=["Milk", "Bins"]),
    "custom:door": doc(title="Door", value="OPEN", level="error", ttl=10),  # expired
}


async def started(data: dict[str, object]) -> SourceTester:
    tester = SourceTester(
        TilesApp(TilesConfig.model_validate({"pages": [PAGE]})), now=NOW, data=data
    )
    await tester.start()
    return tester


async def test_pushed_readings() -> None:
    tester = await started(DATA)
    tiles = tester.app
    assert isinstance(tiles, TilesApp)
    solar, build, todo, door = tiles.readings(NOW)[0]
    assert (solar.text, solar.unit, solar.level, solar.kind) == ("3.42", "kW", "good", "value")
    assert (build.label, build.kind, build.fraction, build.level) == (
        "Deploy",
        "gauge",
        0.72,
        "caution",
    )
    assert (todo.kind, todo.text) == ("text", "Milk · Bins")
    assert (door.label, door.text, door.level) == ("Door", None, "none")  # past its ttl


@pytest.mark.parametrize("size", [(128, 64), (64, 32)], ids=lambda s: f"{s[0]}x{s[1]}")
async def test_pushed_screens(size: tuple[int, int], tmp_path: Path) -> None:
    tester = await started(DATA)
    width, height = size
    screens = 1 if width == 128 else 2
    for n in range(screens):
        image = tester.render(width, height, now=NOW + timedelta(seconds=10 * n)).image
        assert_golden(image, f"tiles_pushed_{width}x{height}_{n}", tmp_path)
