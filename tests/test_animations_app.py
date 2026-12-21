from __future__ import annotations

import time
import zoneinfo
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.apps.animations import SCENES, AnimationsApp, AnimationsConfig, scene_at
from pixelhub.apps.animations.life import EPOCH, GRID, Life, seed, step
from pixelhub.render import Canvas
from pixelhub.sdk import Preferences, RenderContext
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 11, 28, 21, 47, 38, tzinfo=UTC)
PREFS = Preferences(timezone=zoneinfo.ZoneInfo("Europe/London"))
FRAME_BUDGET_S = 0.025
"""Generous per-frame bound for CI; measured here at about 0.1-1.5 ms."""


def app(**values: Any) -> AnimationsApp:
    return AnimationsApp(AnimationsConfig.model_validate(values))


def render(target: AnimationsApp, width: int, height: int, now: datetime = NOW) -> Canvas:
    canvas = Canvas(width, height)
    target.render(canvas, RenderContext(now, width, height, 100, lambda: None, PREFS))
    return canvas


@pytest.mark.parametrize("scene", SCENES)
def test_same_instant_same_frame_and_time_moves_it(scene: str) -> None:
    first = render(app(animation=scene), 128, 64).to_bytes()
    assert render(app(animation=scene), 128, 64).to_bytes() == first  # a fresh instance agrees
    later = render(app(animation=scene), 128, 64, NOW + timedelta(seconds=1)).to_bytes()
    assert later != first
    assert any(first)  # never a blank frame


def test_frames_are_quantised_to_the_frame_rate() -> None:
    target = app(animation="starfield", fps=5)
    a = render(target, 128, 64, NOW).to_bytes()
    assert render(target, 128, 64, NOW + timedelta(seconds=0.05)).to_bytes() == a  # cached
    assert render(target, 128, 64, NOW + timedelta(seconds=0.2)).to_bytes() != a


def test_cycle_moves_through_every_scene() -> None:
    cfg = AnimationsConfig(cycle_minutes=2)
    assert [scene_at(cfg, i * 120.0) for i in range(len(SCENES))] == list(SCENES)
    assert scene_at(AnimationsConfig(animation="life"), 1e9) == "life"


def test_life_follows_the_rules_and_wraps() -> None:
    width = 8
    blinker = [0, 0b00111000, 0, 0, 0, 0, 0, 0]
    turned = step(blinker, width)
    assert turned == [0b00010000, 0b00010000, 0b00010000, 0, 0, 0, 0, 0]
    assert step(turned, width) == blinker
    corners = [0b10000001, 0, 0, 0, 0, 0, 0, 0b10000001]  # one block across the wrapped edges
    assert step(corners, width) == corners


def test_life_board_is_a_function_of_the_generation() -> None:
    generation = EPOCH * 7 + 123
    cached = Life()
    for g in range(EPOCH * 7, generation + 1):
        cached.board(g)
    assert cached.board(generation) == Life().board(generation)
    assert Life().board(EPOCH * 7)[0] == seed(7, *GRID)


@pytest.mark.parametrize("scene", SCENES)
def test_render_time_per_frame(scene: str) -> None:
    target = app(animation=scene, fps=20)
    render(target, 128, 64)  # warm the per-size tables and the Life board
    times = []
    for i in range(1, 41):
        start = time.perf_counter()
        render(target, 128, 64, NOW + timedelta(seconds=i / 20))
        times.append(time.perf_counter() - start)
    assert sorted(times)[len(times) // 2] < FRAME_BUDGET_S


@pytest.mark.parametrize(
    ("name", "values", "offset"),
    [
        ("starfield", {"animation": "starfield"}, 0.0),
        ("starfield_clock", {"animation": "starfield", "clock": "corner"}, 0.6),
        ("plasma", {"animation": "plasma"}, 0.0),
        ("plasma_ocean_clock", {"animation": "plasma", "palette": "ocean", "clock": "center"}, 2.0),
        ("rain", {"animation": "rain"}, 0.0),
        ("rain_later", {"animation": "rain"}, 1.5),
        ("bounce", {"animation": "bounce"}, 0.0),
        ("bounce_later", {"animation": "bounce", "wordmark": "HELLO"}, 9.0),
        ("life", {"animation": "life"}, 0.0),
        ("fireworks", {"animation": "fireworks"}, 0.3),
        ("fireworks_later", {"animation": "fireworks"}, 1.8),
    ],
)
@pytest.mark.parametrize("size", [(128, 64), (64, 32)])
def test_animations_golden(
    tmp_path: Path, name: str, values: dict[str, Any], offset: float, size: tuple[int, int]
) -> None:
    width, height = size
    canvas = render(app(**values), width, height, NOW + timedelta(seconds=offset))
    assert_golden(canvas.image, f"animations_{name}_{width}x{height}", tmp_path)
