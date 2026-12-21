"""Paper refreshes should reflect new readings, not the time of a retry."""

from datetime import datetime, timedelta

import pytest

from pixelhub.apps.weather import WeatherApp, WeatherConfig
from pixelhub.devices.link import DeviceLink
from pixelhub.sdk import Canvas, DataState, Freshness, RenderContext, RenderProfile
from pixelhub.sdk.hires import Style
from pixelhub.sdk.page import draw_page, updated_text
from pixelhub.sdk.testing import AppTester, snapshot
from tests.test_data_apps import LONDON, NOW, forecast


@pytest.mark.parametrize("initial", [None, RuntimeError("Offline")], ids=["waiting", "error"])
async def test_weather_pulls_only_change_on_success(initial: Exception | None) -> None:
    tester = AppTester(
        WeatherApp(WeatherConfig()), now=NOW, preferences=LONDON, data={"open-meteo": initial}
    )
    await tester.start()
    link = DeviceLink("paper", lambda: 0.0)

    def pull(at: datetime) -> int:
        image = tester.render(792, 272, at, profile=RenderProfile.EINK).image
        frame = link.pull_frame(
            image,
            lambda: image,
            rendered_at=at,
            fmt="MONO1",
            compression="none",
            window_bits=15,
            eink=True,
        )
        return frame.frame_id

    first = pull(NOW)
    assert pull(NOW + timedelta(minutes=1)) == first
    sub = tester.subscriptions["open-meteo"]
    reading = forecast()
    fetched = NOW + timedelta(minutes=5)
    sub.set(snapshot(reading, fetched))
    current = pull(fetched)
    assert current != first
    later = fetched + timedelta(minutes=5)
    assert pull(later) == current
    sub.set(snapshot(reading, later))
    assert pull(later) != current


def test_narrow_paper_keeps_sim_and_distinguishes_unknown_from_computed() -> None:
    def page(at: datetime, data: Freshness | None, updated: datetime | None = None) -> bytes:
        ctx = RenderContext(at, 128, 296, 100, lambda: None, LONDON, profile=RenderProfile.EINK)
        canvas = Canvas(ctx.width, ctx.height)
        draw_page(canvas, ctx, Style.paper(), title="Status", data=data, updated=updated)
        return canvas.image.tobytes()

    waiting = Freshness(DataState.WAITING, simulated=True)
    later = NOW + timedelta(minutes=1)
    assert page(NOW, waiting) == page(later, waiting)
    assert page(NOW, waiting) != page(NOW, Freshness(DataState.WAITING))
    assert page(NOW, waiting) != page(NOW, waiting, NOW)
    assert page(NOW, waiting, NOW) == page(later, waiting, NOW)
    assert page(NOW, None) != page(later, None)


def test_missing_timestamp_is_explicit() -> None:
    ctx = RenderContext(NOW, 792, 272, 100, lambda: None, LONDON, profile=RenderProfile.EINK)
    assert updated_text(None, ctx) == "Updated --"


@pytest.mark.parametrize("state", [DataState.ERROR, DataState.WAITING])
def test_colour_timestamp_requires_a_reading(state: DataState) -> None:
    def page(at: datetime, updated: datetime | None) -> bytes:
        ctx = RenderContext(at, 800, 480, 100, lambda: None, LONDON, profile=RenderProfile.COLOUR)
        canvas = Canvas(ctx.width, ctx.height)
        draw_page(
            canvas, ctx, Style.colour(), title="Status", data=Freshness(state), updated=updated
        )
        return canvas.to_bytes()

    later = NOW + timedelta(minutes=1)
    assert page(NOW, None) == page(later, None)
    assert page(NOW, None) != page(NOW, NOW)
    assert page(NOW, NOW) == page(later, NOW)
