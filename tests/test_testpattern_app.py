from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import ValidationError

from pixelhub.apps.testpattern import Pattern
from pixelhub.apps.testpattern import TestPatternApp as PatternApp
from pixelhub.apps.testpattern import TestPatternConfig as PatternConfig
from pixelhub.render import Canvas
from pixelhub.sdk import RenderContext
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)


def render(width: int, height: int, now: datetime = NOW, **config: Any) -> Canvas:
    app = PatternApp(PatternConfig.model_validate(config))
    canvas = Canvas(width, height)
    app.render(canvas, RenderContext(now, width, height, 100, lambda: None))
    return canvas


@pytest.mark.parametrize("pattern", ["bars", "grid", "gradient"])
@pytest.mark.parametrize(("width", "height"), [(128, 64), (64, 32)])
def test_pattern_golden(tmp_path: Path, pattern: str, width: int, height: int) -> None:
    assert_golden(
        render(width, height, pattern=pattern).image,
        f"testpattern_{pattern}_{width}x{height}",
        tmp_path,
    )


@pytest.mark.parametrize(
    ("pattern", "color"),
    [
        ("red", (255, 0, 0)),
        ("green", (0, 255, 0)),
        ("blue", (0, 0, 255)),
        ("white", (255, 255, 255)),
    ],
)
def test_solid_fills(pattern: str, color: tuple[int, int, int]) -> None:
    canvas = render(16, 8, pattern=pattern)
    assert canvas.to_bytes() == bytes(color) * (16 * 8)


def test_grid_marks_panel_seams() -> None:
    canvas = render(128, 64, pattern="grid")
    assert canvas.get_pixel(63, 10) == canvas.get_pixel(64, 10) == (255, 40, 40)
    assert canvas.get_pixel(0, 10) == (255, 255, 255)


def test_walk_visits_pixels_in_raster_order() -> None:
    def lit(now: datetime) -> list[tuple[int, int]]:
        canvas = render(16, 8, now, pattern="walk", walk_rate=10)
        return [(x, y) for y in range(8) for x in range(16) if canvas.get_pixel(x, y) != (0, 0, 0)]

    epoch_index = int(NOW.timestamp() * 10) % 128
    assert lit(NOW) == [(epoch_index % 16, epoch_index // 16)]
    after = int((NOW + timedelta(seconds=0.1)).timestamp() * 10) % 128
    assert lit(NOW + timedelta(seconds=0.1)) == [(after % 16, after // 16)]


def test_cycle_changes_pattern_every_period() -> None:
    config = {"cycle": ["red", "blue"], "cycle_seconds": 5}
    start = datetime.fromtimestamp(1_800_000_000, tz=UTC)  # a multiple of 10 s
    assert render(8, 8, start, **config).get_pixel(0, 0) == (255, 0, 0)
    assert render(8, 8, start + timedelta(seconds=4.9), **config).get_pixel(0, 0) == (255, 0, 0)
    assert render(8, 8, start + timedelta(seconds=5), **config).get_pixel(0, 0) == (0, 0, 255)
    assert render(8, 8, start + timedelta(seconds=10), **config).get_pixel(0, 0) == (255, 0, 0)


def test_state_reports_config() -> None:
    app = PatternApp(PatternConfig(pattern=Pattern.GRID))
    assert app.state()["pattern"] == "grid"


@pytest.mark.parametrize("config", [{"pattern": "plaid"}, {"walk_rate": 50}, {"cycle_seconds": 0}])
def test_invalid_config(config: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        PatternConfig.model_validate(config)


def test_bars_cover_every_column_at_odd_widths() -> None:
    canvas = render(13, 8, pattern="bars")
    assert canvas.get_pixel(0, 0) == (255, 255, 255)
    assert canvas.get_pixel(12, 7) == (0, 0, 0)
    colours = {canvas.get_pixel(x, 0) for x in range(13)}
    assert len(colours) == 8
