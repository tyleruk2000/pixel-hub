"""Dashboard tiles: configuration, readings, thresholds and events, and every screen
at 128x64 and 64x32 (goldens)."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from pixelhub.apps.tiles import TilesApp
from pixelhub.apps.tiles_model import Thresholds, Tile, TilesConfig
from pixelhub.apps.tiles_screens import chunk_size, grid
from pixelhub.sdk import UpdateContext
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.testing import snapshot
from tests.golden import assert_golden
from tests.integrations.tiles_helpers import SourceTester

NOW = datetime(2026, 11, 29, 14, 0, 5, tzinfo=UTC)
SIZES = ((128, 64), (64, 32))


def tile(label: str, topic: str, **extra: Any) -> dict[str, Any]:
    return {"label": label, "source": {"kind": "mqtt", "topic": topic}, **extra}


ENERGY = {
    "title": "Energy",
    "tiles": [
        tile("Solar", "pv", expression="value", unit="W", kind="sparkline", decimals=0),
        tile(
            "Battery",
            "soc",
            expression="value",
            unit="%",
            kind="gauge",
            thresholds={"warn": 30, "alert": 15, "direction": "below", "emit_event": True},
        ),
        tile(
            "Grid", "grid", expression="value", unit="W", thresholds={"warn": 2000, "alert": 4000}
        ),
        tile("Load", "load", expression="value", unit="W"),
        tile("Batt V", "volt", expression="value", unit="V", decimals=1),
        {
            "label": "Inverter",
            "source": {"kind": "homeassistant", "entity_id": "switch.inverter"},
            "expression": "state",
            "kind": "indicator",
        },
    ],
}
HOME = {
    "title": "Home",
    "tiles": [
        {
            "label": "Washer",
            "source": {"kind": "custom", "source": "hook"},
            "expression": "status",
            "kind": "text",
        },
        tile("Missing", "nothing", expression="value"),
    ],
}
DATA: dict[str, object] = {
    "mqtt:pv": {"value": 2140.4},
    "mqtt:soc": {"value": 22},
    "mqtt:grid": {"value": -310},
    "mqtt:load": {"value": 1830},
    "mqtt:volt": {"value": 52.37},
    "ha:switch.inverter": {"state": "on", "attributes": {}},
    "custom:hook": {"status": "Rinse cycle"},
    "mqtt:nothing": None,
}


def app(*pages: dict[str, Any], **config: Any) -> TilesApp:
    return TilesApp(TilesConfig.model_validate({"pages": list(pages), **config}))


async def started(tiles: TilesApp, data: dict[str, object] | None = None) -> SourceTester:
    tester = SourceTester(tiles, now=NOW, data=DATA if data is None else data)
    await tester.start()
    return tester


# -- configuration -------------------------------------------------------------------------


def test_config_validation() -> None:
    assert TilesConfig().pages == ()
    with pytest.raises(ValidationError, match="unknown filter"):
        Tile.model_validate(tile("x", "t", expression="value | eval"))
    with pytest.raises(ValidationError, match="wildcards"):
        Tile.model_validate(tile("x", "a/#"))
    with pytest.raises(ValidationError, match="max must be greater"):
        Tile.model_validate(tile("x", "t", min=5, max=5))
    with pytest.raises(ValidationError, match="beyond the amber"):
        Thresholds(warn=30, alert=50, direction="below")
    with pytest.raises(ValidationError):
        TilesConfig.model_validate({"pages": [{"tiles": [tile(str(i), "t") for i in range(7)]}]})
    with pytest.raises(ValidationError):
        TilesConfig.model_validate({"pages": [{"tiles": []}]})


def test_threshold_levels() -> None:
    above = Thresholds(warn=10, alert=20)
    assert [above.level(v) for v in (None, 5, 10, 19.9, 20)] == [
        "none",
        "good",
        "caution",
        "caution",
        "alert",
    ]
    below = Thresholds(warn=30, alert=15, direction="below")
    assert [below.level(v) for v in (50, 30, 15)] == ["good", "caution", "alert"]
    assert Thresholds().level(99) == "none"


def test_layout_helpers() -> None:
    body = Rect(2, 9, 124, 46)
    assert [len(grid(body, n)) for n in range(7)] == [0, 1, 2, 3, 4, 5, 6]
    two_rows = grid(body, 6)
    assert {c.y for c in two_rows} == {9, 32}
    assert all(c.right <= body.right and c.bottom <= body.bottom for c in two_rows)
    assert chunk_size(128, 64) == 6
    assert chunk_size(64, 32) == 2
    assert chunk_size(128, 32) == 2


# -- readings ------------------------------------------------------------------------------


async def test_readings_extract_format_and_never_invent() -> None:
    tester = await started(app(ENERGY, HOME))
    tiles = tester.app
    assert isinstance(tiles, TilesApp)
    energy, home = tiles.readings(NOW)
    assert [r.text for r in energy] == ["2140", "22", "-310", "1830", "52.4", "ON"]
    assert [r.level for r in energy] == ["none", "caution", "good", "none", "none", "none"]
    assert energy[1].fraction == pytest.approx(0.22)
    assert energy[5].on is True
    assert home[0].text == "Rinse cycle"
    assert home[1].text is None  # no data: drawn as --
    state = tiles.state()
    assert state["pages"][0]["tiles"][0]["value"] == 2140.4
    assert state["pages"][1]["tiles"][1]["state"] == "waiting"


async def test_simulated_values_skip_the_path_but_keep_formatters() -> None:
    sim = snapshot(42.26, NOW, simulated=True)
    tester = await started(
        app({"tiles": [tile("T", "t", expression="data.x | round(1)", unit="C")]}),
        {"mqtt:t": sim},
    )
    [[reading]] = tester.app.readings(NOW)  # type: ignore[attr-defined]
    assert reading.text == "42.3"
    assert reading.simulated


async def test_unknown_custom_source_is_reported_not_fatal() -> None:
    tiles = app({"title": "X", "tiles": [{"source": {"kind": "custom", "source": "gone"}}]})
    tester = SourceTester(tiles, now=NOW)

    def missing(_ref: object) -> object:
        raise LookupError("no custom source 'gone'")

    context = tester.context()
    await tiles.start(dataclasses.replace(context, _resolve_source=missing))
    canvas = tester.render(128, 64)
    assert canvas.image.getbbox() is not None


# -- thresholds and events -----------------------------------------------------------------


async def test_entering_red_raises_one_threshold_event() -> None:
    tester = await started(app(ENERGY), {**DATA, "mqtt:soc": {"value": 40}})
    tiles = tester.app
    tester.set("mqtt:soc", {"value": 12})
    for seconds in (5, 10, 15):
        await tiles.update(UpdateContext(NOW + timedelta(seconds=seconds), lambda: None))
    [event] = tester.events
    assert (event.source, event.kind) == ("tiles", "threshold")
    assert event.title == "Battery 12 %"
    assert event.detail == "Energy"
    assert event.dedupe_key == "tiles:0:1"
    tester.set("mqtt:soc", {"value": 50})
    await tiles.update(UpdateContext(NOW + timedelta(seconds=20), lambda: None))
    tester.set("mqtt:soc", {"value": 10})
    await tiles.update(UpdateContext(NOW + timedelta(seconds=25), lambda: None))
    assert len(tester.events) == 2  # left red and came back


async def test_no_event_without_opt_in_or_for_stale_data() -> None:
    tester = await started(app(ENERGY))
    tester.set("mqtt:grid", {"value": 9000})
    await tester.app.update(UpdateContext(NOW, lambda: None))
    assert tester.events == []  # grid has thresholds but no emit_event
    old = snapshot({"value": 1}, NOW - timedelta(hours=2), stale_after=timedelta(minutes=15))
    tester.set("mqtt:soc", old)
    await tester.app.update(UpdateContext(NOW, lambda: None))
    assert tester.events == []


async def test_sparkline_history_is_bounded_and_sampled() -> None:
    tester = await started(app(ENERGY))
    tiles = tester.app
    assert isinstance(tiles, TilesApp)
    for i in range(200):
        at = NOW + timedelta(seconds=75 * (i + 1))
        tester.set("mqtt:pv", {"value": i}, now=at)
        await tiles.update(UpdateContext(at, lambda: None))
    history = tiles.readings(tester.now)[0][0].history
    assert len(history) == 48
    assert history[-1] == 199


# -- screens -------------------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
async def test_screens(size: tuple[int, int], tmp_path: Path) -> None:
    tester = await started(app(ENERGY, HOME))
    width, height = size
    screens = 2 if width == 128 else 4
    for n in range(screens):
        at = NOW + timedelta(seconds=10 * n)
        image = tester.render(width, height, now=at).image
        assert_golden(image, f"tiles_{width}x{height}_{n}", tmp_path)


async def test_empty_and_stale_screens(tmp_path: Path) -> None:
    tester = await started(app())
    assert_golden(tester.render(128, 64).image, "tiles_empty_128x64", tmp_path)
    old = snapshot({"value": 7}, NOW - timedelta(hours=1), stale_after=timedelta(minutes=15))
    tester = await started(
        app({"title": "Out", "tiles": [tile("Temp", "t", expression="value")]}), {"mqtt:t": old}
    )
    assert_golden(tester.render(128, 64).image, "tiles_stale_128x64", tmp_path)


async def test_simulated_threshold_cannot_interrupt_or_mask_real_reading() -> None:
    tester = await started(app(ENERGY), {**DATA, "mqtt:soc": snapshot(12, NOW, simulated=True)})
    assert not tester.events
    tester.set("mqtt:soc", {"value": 12})
    await tester.app.update(UpdateContext(NOW, lambda: None))
    assert [e.title for e in tester.events] == ["Battery 12 %"]
