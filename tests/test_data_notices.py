"""Public displays must never show exception text from a failed subscription."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from PIL import ImageChops

from pixelhub.render import Canvas
from pixelhub.sdk import RenderContext, RenderProfile
from pixelhub.sdk.data import DataState, Freshness
from pixelhub.sdk.hires import Style
from pixelhub.sdk.page import draw_page, draw_page_data_notice
from pixelhub.sdk.screen import Rect, draw_data_notice
from tests.golden import assert_golden


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        ("ConnectError: private.server", "No connection"),
        ("request timed out (ReadTimeout)", "Timed out"),
        ("HTTP 403 Forbidden", "Access denied"),
        ("HTTP 429 Too Many Requests", "Rate limited"),
        ("ValueError: http://private/403", "No data"),
        (None, "No data"),
    ],
)
def test_public_failure_labels(error: str | None, expected: str) -> None:
    assert Freshness(DataState.ERROR, error=error).failure_label == expected


@pytest.mark.parametrize(
    ("width", "height", "style"),
    [(62, 24, None), (124, 46, None), (240, 430, Style.colour()), (720, 180, Style.paper())],
)
def test_notice_keeps_provider_details_private(
    width: int, height: int, style: Style | None
) -> None:
    rect = Rect(4, 4, width, height)

    def display(state: DataState, error: str | None = None) -> bytes:
        canvas = Canvas(width + 8, height + 8, style.background if style else (0, 0, 0))
        blank = canvas.image.copy()
        data = Freshness(state, error=error)
        if style:
            shown = draw_page_data_notice(canvas, style, rect, data)
        else:
            shown = draw_data_notice(canvas, rect, data)
        assert shown != data.has_data
        bounds = ImageChops.difference(canvas.image, blank).getbbox()
        if shown:
            assert bounds
            left, top, right, bottom = bounds
            assert left >= rect.x
            assert top >= rect.y
            assert right <= rect.right
            assert bottom <= rect.bottom
        else:
            assert not bounds
        return canvas.to_bytes()

    failure = display(DataState.ERROR, "private.host")
    assert failure == display(DataState.ERROR, "customer-name")
    assert failure != display(DataState.WAITING)
    assert display(DataState.OK) == display(DataState.STALE, "private.host")


@pytest.mark.parametrize(
    ("w", "h", "profile"),
    [
        (128, 296, RenderProfile.EINK),
        (296, 128, RenderProfile.EINK),
        (240, 536, RenderProfile.COLOUR),
    ],
)
def test_native_failure_notice(tmp_path: Path, w: int, h: int, profile: RenderProfile) -> None:
    ctx = RenderContext(datetime(2026, 1, 1, tzinfo=UTC), w, h, 100, lambda: None, profile=profile)
    style = Style.paper() if profile is RenderProfile.EINK else Style.colour()
    canvas = Canvas(w, h)
    data = Freshness(DataState.ERROR, simulated=True, error="ConnectError: private.host")
    body = draw_page(canvas, ctx, style, title="Weather", data=data)
    assert draw_page_data_notice(canvas, style, body, data)
    assert_golden(canvas.image, f"notice_error_{w}x{h}", tmp_path)
