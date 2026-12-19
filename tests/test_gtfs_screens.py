"""GTFS boards show stop-local estimates and only current trips."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from pixelhub.apps.gtfs import screens
from pixelhub.providers.gtfs import Board, Departure
from pixelhub.render import Canvas
from pixelhub.sdk import DataState, Freshness, Preferences, RenderContext, RenderProfile
from tests.golden import assert_golden

NOW = datetime(2026, 12, 19, 19, 8, tzinfo=UTC)
SIM = Freshness(DataState.OK, simulated=True)
BOARD = Board(
    "Central Square",
    "America/New_York",
    NOW,
    (
        Departure("1", "Harvard Square", NOW + timedelta(minutes=3), "estimated"),
        Departure("47", "Broadway", None, "cancelled"),
        Departure("CT1", "Boston Medical Center", NOW + timedelta(minutes=7), "estimated"),
        Departure("70", "Waltham", None, "skipped"),
        Departure("83", "Rindge Avenue", None, "unknown"),
    ),
)
SIZES = (
    (128, 64, RenderProfile.MATRIX),
    (64, 32, RenderProfile.MATRIX),
    (792, 272, RenderProfile.EINK),
    (272, 792, RenderProfile.EINK),
    (296, 128, RenderProfile.EINK),
    (128, 296, RenderProfile.EINK),
    (800, 480, RenderProfile.COLOUR),
    (240, 536, RenderProfile.COLOUR),
)


def _frame(
    w: int,
    h: int,
    profile: RenderProfile,
    board: Board | None = BOARD,
    data: Freshness = SIM,
    *,
    configured: bool = True,
    attribution: str = "MassDOT",
    now: datetime = NOW,
) -> Canvas:
    canvas = Canvas(w, h)
    ctx = RenderContext(now, w, h, 100, lambda: None, Preferences(timezone=UTC), profile)
    screens.render(canvas, ctx, board, data, attribution, configured=configured)
    return canvas


@pytest.mark.parametrize(("w", "h", "profile"), SIZES)
def test_simulated_departures(tmp_path: Path, w: int, h: int, profile: RenderProfile) -> None:
    canvas = _frame(w, h, profile)
    if profile == RenderProfile.EINK:
        colors = canvas.image.getcolors(maxcolors=2)
        assert colors
        assert {rgb for _, rgb in colors} == {(0, 0, 0), (255, 255, 255)}
    assert_golden(canvas.image, f"gtfs_{w}x{h}_{profile.value}", tmp_path)


@pytest.mark.parametrize(("w", "h", "profile"), SIZES)
def test_unavailable_and_empty_boards(w: int, h: int, profile: RenderProfile) -> None:
    def pixels(board: Board | None, data: Freshness, *, configured: bool = True) -> bytes:
        return _frame(w, h, profile, board, data, configured=configured).to_bytes()

    waiting = Freshness(DataState.WAITING)
    failed = Freshness(DataState.ERROR, error="private URL")
    stale = Freshness(DataState.STALE, age=timedelta(minutes=4))
    empty = replace(BOARD, departures=())
    assert pixels(BOARD, stale) == pixels(empty, stale)
    assert pixels(None, failed) == pixels(None, replace(failed, error="private ID"))
    states = {
        pixels(empty, Freshness(DataState.OK)),
        pixels(empty, stale),
        pixels(None, failed),
        pixels(None, waiting),
        pixels(None, waiting, configured=False),
    }
    assert len(states) == 5


@pytest.mark.parametrize(("w", "h", "profile"), SIZES)
def test_credit_and_simulation_visible(w: int, h: int, profile: RenderProfile) -> None:
    live = Freshness(DataState.OK)
    board = replace(BOARD, stop="A very long station name at the end of the line")
    frame = _frame(w, h, profile, board, live).to_bytes()
    assert frame != _frame(w, h, profile, board, live, attribution="Metro").to_bytes()
    assert frame != _frame(w, h, profile, board).to_bytes()


@pytest.mark.parametrize(("w", "h", "profile"), SIZES)
def test_disrupted_trips_do_not_advertise_a_departure(
    w: int, h: int, profile: RenderProfile
) -> None:
    def pixels(trip: Departure) -> bytes:
        return _frame(w, h, profile, replace(BOARD, departures=(trip,))).to_bytes()

    trip = BOARD.departures[0]
    cancelled = replace(trip, status="cancelled")
    skipped = replace(trip, status="skipped")
    unknown = replace(trip, status="unknown")
    assert len({pixels(trip), pixels(cancelled), pixels(skipped), pixels(unknown)}) == 4
    for item in (cancelled, skipped, unknown):
        assert pixels(item) == pixels(replace(item, when=None))


def test_missing_paper_update_time_never_uses_render_clock() -> None:
    board = replace(BOARD, as_of=None)
    frame = _frame(792, 272, RenderProfile.EINK, board)
    later = _frame(792, 272, RenderProfile.EINK, board, now=NOW + timedelta(minutes=1))
    assert frame.to_bytes() == later.to_bytes()
