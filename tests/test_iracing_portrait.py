"""Native iRacing portrait layouts, from the bundled recording."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from pixelhub.apps.iracing import IRacingApp
from pixelhub.apps.iracing.config import IRacingConfig, Page
from pixelhub.render import Align, Canvas
from pixelhub.sdk import Preferences, RenderProfile, panels
from pixelhub.sdk.hires import Style, draw_label
from tests.golden import assert_golden
from tests.test_iracing_app import IN_STALL, ON_TRACK, YELLOW_ONSET, replay


@pytest.fixture
def lettering(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Check the final glyph positions, including the individual tracked label letters."""
    drawn: dict[str, int] = {}
    original = Canvas.scaled_text

    def record_label(canvas: Canvas, style: Style, x: int, y: int, text: str, **kw: Any) -> int:
        drawn[text] = kw["size"]
        return draw_label(canvas, style, x, y, text, **kw)

    def record(canvas: Canvas, x: int, y: int, text: str, size: int, *args: Any, **kw: Any) -> int:
        width = original(canvas, x, y, text, size, *args, **kw)
        align = kw.get("align")
        left = x - (width if align is Align.RIGHT else width // 2 if align is Align.CENTER else 0)
        assert 0 <= left <= left + width <= canvas.width, text
        assert 0 < y < canvas.height, text
        drawn[text] = size
        return width

    monkeypatch.setattr(Canvas, "scaled_text", record)
    monkeypatch.setattr(panels, "draw_label", record_label)
    return drawn


@pytest.mark.parametrize(
    ("page", "offset", "name"),
    [
        ("dash", ON_TRACK, "dash"),
        ("dash", YELLOW_ONSET + 1, "yellow"),
        ("timing", ON_TRACK, "timing"),
        ("session", ON_TRACK, "session"),
        ("relative", ON_TRACK, "relative"),
        ("standings", ON_TRACK, "standings"),
        ("fuel", ON_TRACK, "fuel_track"),
        ("fuel", IN_STALL, "fuel"),
    ],
)
async def test_portrait_pages(
    page: Page, offset: float, name: str, tmp_path: Path, lettering: dict[str, int]
) -> None:
    r = await replay(offset, IRacingConfig(pages=[page]))
    canvas = r.tester.render(240, 536, profile=RenderProfile.COLOUR)
    assert not any("…" in text for text in lettering)
    if page == "dash":
        if name == "dash":
            assert {"122", "KPH", "1x/17", "-0.30", "1.4 laps EST"} <= lettering.keys()
            assert lettering["122"] >= 36
        else:
            assert "YELLOW · SIM" in lettering
    else:
        assert "SIM" in lettering
    if page in ("relative", "standings"):
        assert {"Sam Carter", "PIT", "+13.6" if page == "relative" else "+18.3"} <= lettering.keys()
    assert_golden(canvas.image, f"iracing_{name}_240x536_colour", tmp_path)


@pytest.mark.parametrize(("width", "height"), [(240, 536), (480, 800)])
async def test_portrait_mph(width: int, height: int, lettering: dict[str, int]) -> None:
    r = await replay(ON_TRACK, preferences=Preferences(units="imperial"))
    r.tester.render(width, height, profile=RenderProfile.COLOUR)
    assert {"76", "MPH", "GAL", "1.4 laps EST"} <= lettering.keys()


@pytest.mark.parametrize(("width", "height"), [(240, 536), (800, 480)])
async def test_missing_gap_is_not_a_lead(
    width: int, height: int, lettering: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    r = await replay(ON_TRACK, IRacingConfig(pages=["standings"]))
    app = r.tester.app
    assert isinstance(app, IRacingApp)
    view = app._view(r.tester.render_context(width, height, profile=RenderProfile.COLOUR))
    assert view is not None
    row = replace(view.table[1], gap_s=None)
    monkeypatch.setattr(app, "_view", lambda _ctx: replace(view, table=[row]))
    r.tester.render(width, height, profile=RenderProfile.COLOUR)
    assert "--" in lettering
    assert "Leader" not in lettering
