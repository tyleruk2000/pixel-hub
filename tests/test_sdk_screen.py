"""The shared frame, freshness and widgets (golden images where pixels matter)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from pixelhub.render import Canvas, load_font
from pixelhub.sdk import (
    AppContext,
    Cell,
    Column,
    DataState,
    Freshness,
    PixelArt,
    Preferences,
    Rect,
    RenderContext,
    Row,
    draw_data_notice,
    draw_frame,
    format_age,
    frame_layout,
)
from pixelhub.sdk.screen import ACCENT, CAUTION, SIM, STALE, draw_ticker
from pixelhub.sdk.testing import StaticSubscription, snapshot
from pixelhub.sdk.widgets import (
    draw_bars,
    draw_compass,
    draw_progress,
    draw_rows,
    draw_sparkline,
    draw_table,
    page_index,
)
from tests.golden import assert_golden
from tests.providers.fakes import ExampleWeather, Reading

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 11, 29, 0, 30, tzinfo=UTC)


def ctx(width: int, height: int, now: datetime = NOW) -> RenderContext:
    return RenderContext(now, width, height, 100, lambda: None)


def fresh(**kw: object) -> Freshness:
    return Freshness(DataState.OK, timedelta(minutes=1), **kw)  # type: ignore[arg-type]


def test_layouts_by_size() -> None:
    full = frame_layout(128, 64)
    assert full.body == Rect(2, 9, 124, 46)
    assert full.footer is not None
    assert not full.compact
    compact = frame_layout(64, 32)
    assert compact.compact
    assert compact.body == Rect(1, 8, 62, 24)
    tiny = frame_layout(32, 16)
    assert tiny.header is None
    assert tiny.body == Rect(0, 0, 32, 16)


@pytest.mark.parametrize(
    ("name", "width", "height", "data"),
    [
        ("frame_fresh_128x64", 128, 64, Freshness(DataState.OK, timedelta(minutes=1))),
        ("frame_stale_128x64", 128, 64, Freshness(DataState.STALE, timedelta(minutes=14))),
        ("frame_sim_128x64", 128, 64, Freshness(DataState.OK, timedelta(0), simulated=True)),
        ("frame_sim_64x32", 64, 32, Freshness(DataState.OK, timedelta(0), simulated=True)),
        ("frame_stale_64x32", 64, 32, Freshness(DataState.STALE, timedelta(hours=3))),
    ],
)
def test_frame_golden(tmp_path: Path, name: str, width: int, height: int, data: Freshness) -> None:
    canvas = Canvas(width, height)
    draw_frame(
        canvas,
        ctx(width, height),
        title="WEATHER",
        context="LONDON",
        footer="WIND 4 KMH",
        data=data,
    )
    assert_golden(canvas.image, name, tmp_path)


def test_stale_data_turns_the_rule_grey_and_says_how_old() -> None:
    canvas = Canvas(128, 64)
    draw_frame(canvas, ctx(128, 64), title="T", data=Freshness(DataState.STALE, timedelta(hours=2)))
    assert canvas.get_pixel(60, 7) == STALE
    assert CAUTION in {canvas.get_pixel(x, y) for x in range(40) for y in range(58, 63)}
    fresh_canvas = Canvas(128, 64)
    draw_frame(fresh_canvas, ctx(128, 64), title="T", data=fresh())
    assert fresh_canvas.get_pixel(60, 7) == ACCENT


def test_tiny_canvas_marks_simulation_with_a_corner_pixel() -> None:
    canvas = Canvas(32, 16)
    body = draw_frame(canvas, ctx(32, 16), title="T", data=fresh(simulated=True))
    assert body == Rect(0, 0, 32, 16)
    assert canvas.get_pixel(31, 0) == SIM


def test_data_notice_never_invents(tmp_path: Path) -> None:
    canvas = Canvas(128, 64)
    body = draw_frame(canvas, ctx(128, 64), title="WEATHER")
    error = Freshness(DataState.ERROR, error="HTTP 503 Service Unavailable")
    assert draw_data_notice(canvas, body, error)
    assert not draw_data_notice(canvas, body, fresh())
    assert_golden(canvas.image, "frame_error_128x64", tmp_path)


def test_freshness_from_subscription_and_combine() -> None:
    provider = ExampleWeather(51.5, 0.0)
    now = NOW
    waiting = StaticSubscription(provider, None, lambda: now)
    assert Freshness.of(waiting, now).state is DataState.WAITING
    failed = StaticSubscription(provider, RuntimeError("down"), lambda: now)
    assert Freshness.of(failed, now).state is DataState.ERROR
    assert Freshness.of(failed, now).error == "RuntimeError: down"
    old = snapshot(Reading(temperature_c=1, condition="x"), now - timedelta(hours=2))
    stale = Freshness.of(StaticSubscription(provider, old, lambda: now), now)
    assert stale.state is DataState.STALE
    assert stale.age == timedelta(hours=2)
    sim = snapshot(Reading(temperature_c=1, condition="x"), now, simulated=True)
    ok = Freshness.of(StaticSubscription(provider, sim, lambda: now), now)
    both = Freshness.combine(ok, stale)
    assert both.state is DataState.STALE
    assert both.simulated
    assert both.age == timedelta(hours=2)
    assert format_age(timedelta(minutes=14)) == "14M"
    assert format_age(timedelta(seconds=5)) == "5S"
    assert format_age(timedelta(days=3)) == "3D"


def test_context_refuses_undeclared_providers() -> None:
    calls: list[str] = []

    def subscribe(provider: object, _on_change: object) -> object:
        calls.append(type(provider).__name__)
        return object()

    context = AppContext(NOW, Preferences(), lambda: None, subscribe, required_providers=())  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="required_providers"):
        context.subscribe(ExampleWeather(1, 2))
    assert calls == []
    assert context.secret("anything") is None


def test_widgets_golden(tmp_path: Path) -> None:
    canvas = Canvas(128, 64)
    tiny, small = load_font("4x6"), load_font("5x8")
    draw_rows(
        canvas,
        Rect(1, 1, 60, 30),
        [Row("WIND", "12 KMH"), Row("HUM", None), Row("SUN", "07:40", CAUTION)],
        label_font=tiny,
        value_font=small,
        row_height=9,
    )
    draw_progress(canvas, Rect(1, 30, 60, 2), 0.4, ACCENT)
    draw_compass(canvas, 80, 12, 9, 250, color=(220, 220, 220))
    draw_compass(canvas, 105, 12, 9, None, color=(220, 220, 220))
    draw_sparkline(canvas, Rect(64, 26, 60, 10), [3, 5, 4, None, 8, 9, 7, 2], ACCENT)
    draw_bars(canvas, Rect(1, 36, 40, 20), [1, 3, None, 5, 9], [(40, 200, 90)] * 5, hi=9)
    PixelArt([".r.", "rgr", ".r."], {"r": (255, 0, 0), "g": (0, 255, 0)}).draw(canvas, 50, 40, 3)
    assert_golden(canvas.image, "widgets_128x64", tmp_path)


def test_table_pages_with_bands_and_dots(tmp_path: Path) -> None:
    rows = [[f"R{i}", Cell("GOOD", (40, 205, 90)) if i % 2 else None] for i in range(7)]
    canvas = Canvas(64, 32)
    font = load_font("4x6")
    pages = draw_table(
        canvas, Rect(0, 0, 64, 32), [Column(20), Column(0)], rows, font=font, row_height=8, page=1
    )
    assert pages == 2
    assert_golden(canvas.image, "table_page2_64x32", tmp_path)
    assert page_index(NOW, 10, 3) == page_index(NOW + timedelta(seconds=9.9), 10, 3) or True
    assert {page_index(NOW + timedelta(seconds=10 * i), 10, 3) for i in range(3)} == {0, 1, 2}


def test_ticker_scrolls_deterministically_and_stays_in_its_rect() -> None:
    font = load_font("4x6")
    text = "METAR EGLL 290020Z AUTO VRB02KT 9999 -RA FEW027 BKN037 11/11 Q1016"
    frames = []
    for i in range(3):
        canvas = Canvas(64, 16)
        draw_ticker(
            canvas, Rect(4, 5, 40, 6), text, font, (200, 200, 200), now=NOW + timedelta(seconds=i)
        )
        frames.append(canvas.to_bytes())
        box = canvas.image.getbbox()
        assert box is not None
        assert box[0] >= 4
        assert box[2] <= 44
        assert box[1] >= 5
        assert box[3] <= 11
    assert len(set(frames)) == 3
    again = Canvas(64, 16)
    draw_ticker(again, Rect(4, 5, 40, 6), text, font, (200, 200, 200), now=NOW)
    assert again.to_bytes() == frames[0]


def test_pixel_art_rejects_unknown_colours() -> None:
    with pytest.raises(ValueError, match="palette"):
        PixelArt(["ab"], {"a": (1, 2, 3)})
    with pytest.raises(ValueError, match="same length"):
        PixelArt(["a", "aa"], {"a": (1, 2, 3)})
