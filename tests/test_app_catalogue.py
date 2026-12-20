"""Exercise every registered app's real lifecycle and native renderers, entirely offline."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest

from pixelhub.apps import BUILTIN_APPS
from pixelhub.providers import Provider, Snapshot
from pixelhub.registry import build_registry
from pixelhub.render import Canvas
from pixelhub.sdk import AppPlugin, RenderProfile
from pixelhub.sdk.testing import StaticSubscription, snapshot
from tests.integrations.tiles_helpers import SourceTester
from tests.test_data_apps import LONDON, NOW
from tests.test_hires_apps import assert_paper

SCREENS = (
    (128, 64, RenderProfile.MATRIX),
    (64, 32, RenderProfile.MATRIX),
    (800, 480, RenderProfile.COLOUR),
    (240, 536, RenderProfile.COLOUR),
    (792, 272, RenderProfile.EINK),
)

# Give otherwise empty apps a sample target or select their built-in demo.
CONFIGS: dict[str, dict[str, Any]] = {
    "countdown": {"at_1": "2026-12-25"},
    "tiles": {
        "pages": [
            {
                "tiles": [
                    {
                        "label": "Battery",
                        "unit": "%",
                        "source": {"kind": "mqtt", "topic": "battery"},
                    }
                ]
            }
        ]
    },
    "feed": {"hacker_news": True},
    "ai_usage": {"simulate": True},
    "fitness": {"simulate": True},
    "mountains": {"simulate": True},
    "marine_radar": {"simulate": True},
    "household": {"shopping_list": "Milk, Bread, Apples, Tea"},
    "sports": {"simulate": True},
    "journey": {"simulate": True},
    "metar": {"stations": ["EGLL"]},
    "aprs": {"callsign": "N0CALL"},
    "uk_rail": {"stations": ["KGX"]},
}


class DemoTester(SourceTester):
    """Sample each requested provider directly, without starting fetchers or listeners."""

    def _subscribe(
        self, provider: Provider[Any], on_change: Callable[[Snapshot[Any]], None] | None
    ) -> StaticSubscription[Any]:
        sub = super()._subscribe(provider, on_change)
        sample = provider.simulated().sample(self.now)
        sub.set(snapshot(sample, self.now, simulated=True, stale_after=provider.stale_after))
        return sub


def has_simulation_marker(value: object) -> bool:
    """Some apps report provenance per station, tile or feed."""
    if isinstance(value, dict):
        return value.get("simulated") is True or any(map(has_simulation_marker, value.values()))
    return isinstance(value, (list, tuple)) and any(map(has_simulation_marker, value))


@pytest.fixture
def lettering(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record text submitted to both renderers, including individually spaced letters."""
    words: list[str] = []

    def recording(draw: Callable[..., int]) -> Callable[..., int]:
        def record(canvas: Canvas, x: int, y: int, text: str, *args: Any, **kwargs: Any) -> int:
            words.append(text)
            return draw(canvas, x, y, text, *args, **kwargs)

        return record

    monkeypatch.setattr(Canvas, "text", recording(Canvas.text))
    monkeypatch.setattr(Canvas, "scaled_text", recording(Canvas.scaled_text))
    return words


@pytest.mark.parametrize("app", BUILTIN_APPS, ids=[cls.manifest.id for cls in BUILTIN_APPS])
async def test_native_catalogue(app: type[AppPlugin[Any]], lettering: list[str]) -> None:
    registry = build_registry([app], configs=CONFIGS)
    assert not registry.problems
    plugin = registry.get(app.manifest.id).plugin
    simulated = bool(plugin.manifest.required_providers) or app.manifest.id == "wake"
    tester = DemoTester(plugin, NOW, preferences=LONDON, secrets={"rdm_ldb_api_key": "demo"})
    await tester.start()
    try:
        for width, height, profile in SCREENS:
            assert profile in plugin.manifest.profiles
            lettering.clear()
            image = tester.render(width, height, profile=profile).image
            assert image.size == (width, height)
            # Pillow returns None when the image contains more than one colour.
            assert image.getcolors(maxcolors=1) is None, (width, height)
            if profile is RenderProfile.EINK:
                assert_paper(image)
            if simulated:
                assert "SIM" in "".join(lettering), (width, height)
        state = plugin.state()
        json.dumps(state, allow_nan=False)
        if simulated:
            assert has_simulation_marker(state)
        for sub in tester.by_key.values():
            assert not sub.closed
            assert sub.snapshot is not None
            assert sub.snapshot.simulated
    finally:
        await tester.stop()
    assert all(sub.closed for sub in tester.by_key.values())
