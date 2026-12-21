"""Numeric progress rings share tile sources, thresholds and freshness rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from pixelhub.apps.tiles import TilesApp
from pixelhub.apps.tiles_model import Tile, TilePage, TilesConfig
from pixelhub.sdk import Preferences, RenderProfile
from pixelhub.sdk.sources import MqttRef
from pixelhub.sdk.testing import snapshot
from tests.golden import assert_golden
from tests.integrations.tiles_helpers import SourceTester

if TYPE_CHECKING:
    from pathlib import Path


NOW = datetime(2026, 12, 18, 17, 41, tzinfo=UTC)


def ring(label: str) -> Tile:
    return Tile(label=label, kind="ring", source=MqttRef(topic=label), unit="%", min=10, max=90)


async def started(**values: object) -> SourceTester:
    page = TilePage(title="Storage", tiles=tuple(ring(k) for k in values))
    tester = SourceTester(
        TilesApp(TilesConfig(pages=(page,))),
        NOW,
        Preferences(timezone=UTC),
        data={f"mqtt:{k}": value for k, value in values.items()},
    )
    await tester.start()
    return tester


@pytest.mark.parametrize(
    ("raw", "fraction", "value"),
    [
        (-10, 0, -10),
        (10, 0, 10),
        ("30", 0.25, 30),
        (90, 1, 90),
        (115, 1, 115),
        (True, None, None),
        ("nan", None, None),
        ("offline", None, None),
        (None, None, None),
    ],
)
async def test_measured_value_is_preserved_and_only_fill_clamps(
    raw: object, fraction: float | None, value: float | None
) -> None:
    tester = await started(Drive=raw)
    tester.render(64, 32)
    state = tester.app.state()["pages"][0]["tiles"][0]
    assert state["kind"] == "ring"
    assert state["fraction"] == fraction
    assert state["value"] == value
    assert state["text"] == (str(raw) if value is not None else None)
    await tester.stop()
    assert tester.by_key["mqtt:Drive"].closed


@pytest.mark.parametrize("high", [10, -1, float("inf"), float("nan")])
def test_invalid_range(high: float) -> None:
    with pytest.raises(ValidationError):
        Tile(kind="ring", source=MqttRef(topic="test"), min=10, max=high)


@pytest.mark.parametrize(
    ("width", "height", "profile"),
    [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (792, 272, RenderProfile.EINK),
        (272, 792, RenderProfile.EINK),
        (800, 480, RenderProfile.COLOUR),
        (240, 536, RenderProfile.COLOUR),
        (296, 128, RenderProfile.EINK),
        (128, 296, RenderProfile.EINK),
    ],
)
async def test_progress_golden(
    width: int, height: int, profile: RenderProfile, tmp_path: Path
) -> None:
    tester = await started(
        Disk=snapshot(64, NOW, simulated=True), Cache=snapshot(30, NOW, simulated=True)
    )
    canvas = tester.render(width, height, profile=profile)
    if profile is RenderProfile.EINK:
        assert {c for _, c in canvas.image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
    assert_golden(canvas.image, f"tiles_ring_{width}x{height}_{profile.value}", tmp_path)
    await tester.stop()


async def test_missing_and_stale_ring(tmp_path: Path) -> None:
    tester = await started(Cache=None, Disk=snapshot(68, NOW - timedelta(hours=3)))
    assert_golden(tester.render(64, 32).image, "tiles_ring_missing", tmp_path)
    assert_golden(
        tester.render(792, 272, profile=RenderProfile.EINK).image,
        "tiles_ring_missing_eink",
        tmp_path,
    )
    await tester.stop()


async def test_dense_grid_and_unit_overflow(tmp_path: Path) -> None:
    tester = await started(Alpha=15, Beta=70, Gamma=90, Delta=109, Echo=0, Foxtrot=1234567)
    assert_golden(tester.render(128, 64).image, "tiles_ring_grid", tmp_path)
    await tester.stop()
