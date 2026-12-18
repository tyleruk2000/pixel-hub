"""High-resolution SDK helpers: styles, type, layout maths, label placement, fill
patterns, flaps, refresh helpers, and one golden page of every helper per style."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Literal

import pytest

from pixelhub.devices.encode import decode_pixels, encode_pixels
from pixelhub.devices.profiles import parse_profile
from pixelhub.render import Align, Canvas
from pixelhub.sdk import DataState, Freshness, Preferences, RenderContext, RenderProfile
from pixelhub.sdk.charts import Polar, bar_chart, compass_rose, gauge, line_chart, polar_grid
from pixelhub.sdk.flaps import FlapBoard, cell_frame, draw_flaps, flip_sequence
from pixelhub.sdk.hires import (
    Metrics,
    Style,
    ellipsize,
    fit_size,
    style_for,
    width_of,
    wrap,
)
from pixelhub.sdk.icons import IconName, draw_icon
from pixelhub.sdk.labels import LabelRequest, overlaps, place_labels
from pixelhub.sdk.page import (
    burn_in_offset,
    draw_page,
    next_boundary,
    next_minute,
    quantise,
    updated_text,
)
from pixelhub.sdk.panels import HCell, HCol, grid, panel, stack, table, value_tile
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pattern, Pen, pattern_mask
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 11, 29, 14, 5, 30, tzinfo=UTC)
SIZES = {
    "eink_792x272": (792, 272, RenderProfile.EINK),
    "eink_272x792": (272, 792, RenderProfile.EINK),
    "colour_800x480": (800, 480, RenderProfile.COLOUR),
    "colour_240x536": (240, 536, RenderProfile.COLOUR),
}


def ctx_for(width: int, height: int, profile: RenderProfile, now: datetime = NOW) -> RenderContext:
    return RenderContext(
        now, width, height, 100, lambda: None, Preferences(timezone=UTC), profile=profile
    )


def test_metrics_scale_with_area() -> None:
    assert Metrics.of(792, 272).em == 17
    assert Metrics.of(800, 480).em == 22
    assert Metrics.of(240, 536).em == 13
    assert Metrics.of(128, 64).em == 11  # floor
    assert Metrics.of(272, 792).tall
    assert Metrics.of(792, 272).wide
    paper, screen = Style.paper(), Style.colour()
    assert Metrics.of(240, 536).label_for(paper) >= 13  # paper never goes below crisp sizes
    assert Metrics.of(240, 536).label_for(screen) == Metrics.of(240, 536).label


def test_styles() -> None:
    paper = Style.paper()
    assert {paper.text, paper.muted, paper.faint, paper.alert} == {(0, 0, 0)}
    assert paper.background == (255, 255, 255)
    assert Style.paper(grey=True).muted != (0, 0, 0)
    assert paper.signal((230, 40, 70)) == (0, 0, 0)
    colour = Style.colour()
    assert colour.background == (0, 0, 0)  # true black: AMOLED-safe
    assert colour.signal((230, 40, 70)) == (230, 40, 70)
    assert style_for(ctx_for(10, 10, RenderProfile.EINK)).eink
    assert not style_for(ctx_for(10, 10, RenderProfile.COLOUR)).eink


def test_fitted_text() -> None:
    size = fit_size("Partly cloudy", 200, max_size=80)
    assert width_of("Partly cloudy", size) <= 200 < width_of("Partly cloudy", size + 1)
    assert fit_size("X", 1000, max_size=40, max_cap=14) == 20  # cap height 0.698 em
    assert fit_size("very long text indeed", 10, max_size=40, min_size=9) == 9
    short = ellipsize("London Kings Cross", 20, 120)
    assert short.endswith("…")
    assert width_of(short, 20) <= 120
    assert ellipsize("York", 20, 120) == "York"
    lines = wrap("Delays of up to 20 minutes between York and Leeds", 16, 140)
    assert len(lines) > 1
    assert all(width_of(line, 16) <= 140 for line in lines)


def test_stack_and_grid() -> None:
    rect = Rect(10, 20, 300, 100)
    a, b, c = stack(rect, [50, 1.0, 2.0], gap=10, vertical=False)
    assert (a.x, a.width) == (10, 50)
    assert b.x == 70
    assert c.right == rect.right
    assert abs(c.width - 2 * b.width) <= 2  # the last part takes the rounding
    cells = grid(rect, 3, 2, gap=4)
    assert len(cells) == 6
    assert cells[0].y == cells[2].y < cells[3].y
    assert cells[-1].bottom == rect.bottom


def test_labels_never_overlap_and_stay_inside() -> None:
    bounds = Rect(0, 0, 200, 120)
    requests = [LabelRequest(100 + i % 3, 60 + i % 2, 40, 14) for i in range(12)]
    boxes = place_labels(requests, bounds, gap=3)
    placed = [b for b in boxes if b is not None]
    assert boxes[0] is not None  # the first (most important) always wins
    assert 1 < len(placed) < len(requests)  # crowded: some are dropped, not stacked
    for i, a in enumerate(placed):
        assert bounds.x <= a.x
        assert a.right <= bounds.right
        assert bounds.y <= a.y
        assert a.bottom <= bounds.bottom
        assert not any(overlaps(a, b) for b in placed[i + 1 :])
    obstacle = Rect(100, 40, 80, 40)
    (box,) = place_labels([LabelRequest(100, 60, 40, 14)], bounds, obstacles=[obstacle])
    assert box is not None
    assert not overlaps(box, obstacle)
    assert place_labels([LabelRequest(5, 5, 400, 14)], bounds) == [None]  # cannot fit at all


@pytest.mark.parametrize(
    ("pattern", "share"),
    [
        (Pattern.DOTS, 1 / 8),
        (Pattern.GRID, 1 / 4),
        (Pattern.HATCH, 1 / 6),
        (Pattern.DIAGONAL, 1 / 4),
        (Pattern.CROSS, 1 / 2),
        (Pattern.CHECKER, 1 / 2),
        (Pattern.SOLID, 1.0),
    ],
)
def test_patterns_are_one_bit_and_tile(pattern: Pattern, share: float) -> None:
    mask = pattern_mask(pattern, 48, 48, (0, 0))
    values = list(mask.get_flattened_data())
    assert set(values) <= {0, 255}
    assert values.count(255) / len(values) == pytest.approx(share)
    shifted = pattern_mask(pattern, 48, 48, (3, 1))
    assert shifted.crop((0, 0, 44, 46)).tobytes() == mask.crop((3, 1, 47, 47)).tobytes()


def test_pen_on_paper_draws_only_ink_and_paper() -> None:
    canvas = Canvas(120, 80, (255, 255, 255))
    style = Style.paper()
    with Pen(canvas, style) as pen:
        pen.circle(
            40, 40, 30, fill=style.text, pattern=Pattern.DIAGONAL, outline=style.text, width=2
        )
        pen.line([(0, 0), (119, 79)], style.text, 2)
        pen.arc(80, 40, 25, 0, 270, color=style.text, width=3)
    assert set(canvas.image.convert("L").get_flattened_data()) == {0, 255}


def test_pen_on_colour_is_anti_aliased() -> None:
    canvas = Canvas(60, 60)
    style = Style.colour()
    with Pen(canvas, style) as pen:
        pen.line([(5, 5), (55, 30)], (255, 255, 255), 2)
    greys = set(canvas.image.convert("L").get_flattened_data())
    assert len(greys) > 4  # soft edges


def test_flap_sequence_and_settling() -> None:
    assert flip_sequence("A", "A") == []
    assert flip_sequence("A", "C") == ["B", "C"]
    assert flip_sequence("A", "Z")[-1] == "Z"
    assert len(flip_sequence("A", "Z")) == 4  # capped: a flip settles quickly
    assert flip_sequence("A", "→") == ["→"]
    frame, moving = cell_frame("A", "C", 0.0)
    assert moving
    assert (frame.top, frame.bottom) == ("B", "A")
    frame, moving = cell_frame("A", "C", 5.0)
    assert not moving
    assert frame.top == frame.bottom == "C"


def test_flap_board_animates_changes_deterministically() -> None:
    style = Style.colour()
    board = FlapBoard()
    rect = Rect(0, 0, 200, 40)

    def draw(text: str, at: datetime) -> tuple[bytes, bool]:
        canvas = Canvas(200, 40)
        moving = draw_flaps(canvas, style, rect, text, cells=6, board=board, key="k", now=at)
        return canvas.image.tobytes(), moving

    first, moving = draw("BAW117", NOW)
    assert not moving  # first sight: no flip
    _, moving = draw("BAW118", NOW + timedelta(seconds=1))
    assert moving
    mid, _ = draw("BAW118", NOW + timedelta(seconds=1.07))
    again, _ = draw("BAW118", NOW + timedelta(seconds=1.07))
    assert mid == again  # a pure function of the time since the change
    settled, moving = draw("BAW118", NOW + timedelta(seconds=3))
    assert not moving
    assert settled != first
    paper = Canvas(200, 40, (255, 255, 255))
    assert not draw_flaps(paper, Style.paper(), rect, "BAW", cells=6, board=board, key="p", now=NOW)


def test_refresh_helpers() -> None:
    assert next_minute(NOW) == datetime(2026, 11, 29, 14, 6, tzinfo=UTC)
    assert next_boundary(NOW, 5) == datetime(2026, 11, 29, 14, 10, tzinfo=UTC)
    assert quantise(12.34, 0.5) == 12.5
    assert updated_text(NOW, ctx_for(1, 1, RenderProfile.EINK)) == "Updated 14:05"


def test_burn_in_shift_only_on_emissive_panels() -> None:
    amoled = parse_profile("amoled-240x536").capabilities
    lcd = parse_profile("lcd-800x480").capabilities
    shifts = set()
    for minute in range(9):
        at = NOW + timedelta(minutes=minute)
        ctx = RenderContext(
            at, 10, 10, 100, lambda: None, profile=RenderProfile.COLOUR, capabilities=amoled
        )
        shifts.add(burn_in_offset(ctx))
        lcd_ctx = RenderContext(
            at, 10, 10, 100, lambda: None, profile=RenderProfile.COLOUR, capabilities=lcd
        )
        assert burn_in_offset(lcd_ctx) == (0, 0)
    assert len(shifts) == 9
    assert all(abs(dx) <= 1 and abs(dy) <= 1 for dx, dy in shifts)


def gallery(width: int, height: int, profile: RenderProfile) -> Canvas:
    """Every helper on one page (the visual reference for docs/design-language.md)."""
    ctx = ctx_for(width, height, profile)
    style = style_for(ctx)
    canvas = Canvas(width, height)
    data = Freshness(DataState.STALE, timedelta(hours=2), simulated=True)
    body = draw_page(
        canvas,
        ctx,
        style,
        title="Helpers",
        context="Both styles",
        footer="Footer",
        data=data,
        updated=NOW - timedelta(hours=2),
    )
    m = Metrics.of(width, height)
    left, middle, right = stack(body, [1.0, 1.0, 1.0], gap=m.gap, vertical=m.tall)
    tiles = grid(left, 2, 2, gap=m.gap)
    value_tile(canvas, style, tiles[0], "Temp", "-3°", sub="Feels -7°")
    value_tile(canvas, style, tiles[1], "Wind", "24", unit="km/h", sub="from SW")
    inner = panel(canvas, style, tiles[2], title="Gauge")
    r = min(inner.width, inner.height) / 2 - 2
    gauge(
        canvas,
        style,
        inner.x + inner.width / 2,
        inner.y + inner.height / 2 + r / 5,
        r,
        fraction=0.62,
    )
    inner = panel(canvas, style, tiles[3], title="Compass")
    r = min(inner.width, inner.height) / 2 - 2
    compass_rose(
        canvas, style, inner.x + inner.width / 2, inner.y + inner.height / 2, r, direction_from=225
    )
    top, bottom = stack(middle, [1.0, 1.0], gap=m.gap)
    inner = panel(canvas, style, top, title="Chart")
    bar_chart(canvas, style, inner, [0, 10, 40, 80, 60, 20, 0, 5, 30, 50, 10, 0], hi=100)
    line_chart(canvas, style, inner, [3, 2, 1, 0, -1, 0, 2, 4, 6, 8, 7, 5])
    inner = panel(canvas, style, bottom, title="Icons")
    names = list(IconName)
    per_row = (len(names) + 1) // 2
    size = max(8, min(inner.height // 2 - 4, inner.width // per_row - 4))
    for i, name in enumerate(names):
        x = inner.x + (i % per_row) * (inner.width // per_row)
        y = inner.y + (i // per_row) * (inner.height // 2)
        draw_icon(canvas, style, name, x + 2, y + 2, size=size)
    top, bottom = stack(right, [1.0, 1.0], gap=m.gap)
    polar_grid(canvas, style, Polar.fit(top, inset=4), [(0.33, "5"), (0.66, "10"), (1.0, "15 km")])
    table(
        canvas,
        style,
        bottom,
        [
            HCol(0.4, title="Train"),
            HCol(0.25, Align.CENTER, "Plat"),
            HCol(0.35, Align.RIGHT, "Exp"),
        ],
        [
            ["Kings Cross", "3", "On time"],
            ["Leeds", HCell("4", "inverse"), HCell("14:12", "caution")],
            ["York", "1", HCell("Cancelled", "struck")],
        ],
        size=m.label_for(style) if style.eink else m.label,
    )
    return canvas


@pytest.mark.parametrize("name", sorted(SIZES))
def test_gallery_goldens(tmp_path: Path, name: str) -> None:
    width, height, profile = SIZES[name]
    canvas = gallery(width, height, profile)
    if profile is RenderProfile.EINK:
        image = canvas.image
        mono = decode_pixels(encode_pixels(image, "MONO1"), "MONO1", width, height).convert("RGB")
        assert mono.tobytes() == image.convert("RGB").tobytes()  # nothing for MONO1 to lose
    assert_golden(canvas.image, f"sdk_hires_{name}", tmp_path)


@pytest.mark.parametrize("hour_format", [12, 24])
@pytest.mark.parametrize("stale", [False, True])
def test_narrow_paper_stamp_and_simulated_status(
    hour_format: Literal[12, 24], stale: bool, tmp_path: Path
) -> None:
    ctx = RenderContext(
        NOW,
        128,
        296,
        100,
        lambda: None,
        Preferences(timezone=UTC, hour_format=hour_format),
        profile=RenderProfile.EINK,
    )
    canvas = Canvas(128, 296)
    body = draw_page(
        canvas,
        ctx,
        style_for(ctx),
        title="Status",
        data=Freshness(
            DataState.STALE if stale else DataState.OK, timedelta(hours=2), simulated=True
        ),
    )
    canvas.rect(body.x, body.y, body.width, body.height, (0, 0, 0))
    assert canvas.image.crop((0, body.bottom, 8, 296)).convert("L").getextrema() == (255, 255)
    assert_golden(
        canvas.image, f"narrow_stamp_{hour_format}_{'stale' if stale else 'current'}", tmp_path
    )
