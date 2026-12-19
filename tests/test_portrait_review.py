"""Legibility checks for the narrow native pages, alongside the full-page goldens."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any, Literal

import pytest

from pixelhub.apps.aircraft import AircraftApp, AircraftConfig
from pixelhub.apps.aircraft_track import TrackedFlight
from pixelhub.apps.fitness import FitnessApp, FitnessConfig
from pixelhub.apps.mountains import MountainsApp
from pixelhub.apps.sun_moon import SunMoonApp, SunMoonConfig
from pixelhub.apps.weather_hires import Wx, draw_hours
from pixelhub.render import Canvas
from pixelhub.sdk import Rect, RenderContext, RenderProfile
from pixelhub.sdk.hires import Style
from pixelhub.sdk.testing import AppTester, snapshot
from tests.test_data_apps import LONDON, NOW, forecast
from tests.test_fitness import LOCAL
from tests.test_fitness import NOW as WEEK
from tests.test_hires_pages import SUN_AT, page
from tests.test_mountains import NOW as SUMMIT
from tests.test_mountains import ZONE, config
from tests.test_track_flight import FLIGHT, PREFS, SIM, phase_at
from tests.test_track_flight import page as flight_page


@pytest.fixture
def lettering(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int, int]]:
    """Collect the final lettering, including any ellipses, with baseline and size."""
    drawn: list[tuple[str, int, int]] = []
    original = Canvas.scaled_text

    def record(canvas: Canvas, x: int, y: int, text: str, size: int, *args: Any, **kw: Any) -> int:
        drawn.append((text, y, size))
        return original(canvas, x, y, text, size, *args, **kw)

    monkeypatch.setattr(Canvas, "scaled_text", record)
    return drawn


@pytest.mark.parametrize("name", ["eink_272x792", "colour_240x536", "colour_480x800"])
async def test_track_identity_and_eta(name: str, lettering: list[tuple[str, int, int]]) -> None:
    await flight_page("air", name, flights={**FLIGHT, "label": "Family returning"})
    words = " ".join(text for text, _, _ in lettering)
    assert "FLIGHT BA118" in words
    assert "BRITISH AIRWAYS" in words
    assert "Family returning lands in ~4 h" in words
    assert "London 07:30 EST" in words


async def test_portrait_stale_track_keeps_both_times(lettering: list[tuple[str, int, int]]) -> None:
    at = phase_at(0.5)
    config = AircraftConfig(view="track", tracked=[TrackedFlight(**FLIGHT)])
    data = snapshot(SIM.sample(at), at, simulated=True, stale_after=timedelta(minutes=15))
    tester = AppTester(
        AircraftApp(config),
        now=at,
        preferences=replace(PREFS, hour_format=12),
        data={"adsb-lol": data},
    )
    await tester.start()
    tester.render(272, 792, at + timedelta(minutes=40), profile=RenderProfile.EINK)
    baselines = {text: y for text, y, _ in lettering}
    assert baselines["Seen 3:04 am"] < baselines["Updated 3:04 am"]
    assert {"STALE 40M", "SIM"} <= baselines.keys()


@pytest.mark.parametrize("profile", [RenderProfile.EINK, RenderProfile.COLOUR])
async def test_waiting_track_stamp_is_stable(
    profile: RenderProfile, lettering: list[tuple[str, int, int]]
) -> None:
    at = phase_at(0.5)
    config = AircraftConfig(view="track", tracked=[TrackedFlight(**FLIGHT)])
    tester = AppTester(AircraftApp(config), now=at, preferences=PREFS, data={"adsb-lol": None})
    await tester.start()
    frames = {
        tester.render(792, 272, at + timedelta(minutes=t), profile=profile).image.tobytes()
        for t in (0, 1)
    }
    if profile is RenderProfile.EINK:
        assert len(frames) == 1
    assert any(text == "Updated --" for text, _, _ in lettering)


@pytest.mark.parametrize("style", [Style.paper(), Style.colour()])
def test_temperature_labels_clear_the_curve(
    style: Style, lettering: list[tuple[str, int, int]]
) -> None:
    ctx = RenderContext(NOW, 272, 792, 100, lambda: None, preferences=LONDON)
    canvas = Canvas(272, 792, style.background)
    draw_hours(canvas, style, Rect(15, 0, 242, 160), Wx(forecast(), False, ctx))
    labels = [(text, baseline) for text, baseline, _ in lettering if text.endswith("°")]
    assert len(labels) >= 4
    assert len({baseline for _, baseline in labels}) == 1


@pytest.mark.parametrize("name", ["eink_272x792", "colour_240x536"])
@pytest.mark.parametrize("clock", [12, 24])
async def test_sun_facts_fit(
    name: str, clock: Literal[12, 24], lettering: list[tuple[str, int, int]]
) -> None:
    await page(
        lambda: SunMoonApp(SunMoonConfig()),
        {},
        SUN_AT,
        name,
        prefs=replace(LONDON, hour_format=clock),
    )
    assert any(text == "8 h 15 min" for text, _, _ in lettering)
    if clock == 12:
        assert any(text == "11:48 am" for text, _, _ in lettering)


@pytest.mark.parametrize(("width", "height"), [(128, 296), (296, 128)])
async def test_compact_fitness(
    width: int, height: int, lettering: list[tuple[str, int, int]]
) -> None:
    app = FitnessApp(
        FitnessConfig(
            simulate=True,
            goal_km=40,
            goal_minutes=200,
            race_date="2027-01-10",
            race_name="City 10K",
        )
    )
    tester = AppTester(app, WEEK, preferences=LOCAL)
    await tester.start()
    tester.render(width, height, profile=RenderProfile.EINK)
    assert min(size for _, _, size in lettering) >= 13
    labels = {text for text, _, _ in lettering}
    assert {"3h20m", "40km", "7.2km", "23d", "CITY 10K"} <= labels
    assert not any("…" in text for text in labels)


@pytest.mark.parametrize(("width", "height"), [(128, 296), (296, 128)])
async def test_compact_summit(
    width: int, height: int, lettering: list[tuple[str, int, int]]
) -> None:
    app = MountainsApp(config(name="North Peak", avalanche_zone=ZONE, simulate=True))
    tester = AppTester(app, SUMMIT)
    await tester.start()
    tester.render(width, height, profile=RenderProfile.EINK)
    assert min(size for _, _, size in lettering) >= 13
    labels = {text for text, _, _ in lettering}
    assert {ZONE, "19 Dec 00:00Z", "18 Dec 14Z +5h", "1840m"} <= labels
    assert any("3/5" in text for text in labels)
    assert any("North Peak" in text for text in labels)
