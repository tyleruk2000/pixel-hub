from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import httpx
import pytest
from pydantic import ValidationError

from pixelhub.apps.air_quality import AirQualityApp, AirQualityConfig, band
from pixelhub.providers.air_quality import AirQuality, AirReading
from pixelhub.sdk import Location, Preferences, RenderProfile
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 12, 18, 22, 9, tzinfo=UTC)
PREFS = Preferences(timezone=UTC, location=Location("London", 51.51, -0.13))


@pytest.mark.asyncio
async def test_public_api_request_and_recorded_values() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "air-quality-api.open-meteo.com"
        assert request.url.path == "/v1/air-quality"
        assert request.url.params["latitude"] == "51.51"
        assert request.url.params["timeformat"] == "unixtime"
        assert (
            request.url.params["current"] == "european_aqi,us_aqi,pm2_5,pm10,nitrogen_dioxide,ozone"
        )
        return httpx.Response(
            200,
            json={
                "current": {
                    "time": 1797631200,
                    "interval": 3600,
                    "european_aqi": 37,
                    "us_aqi": 23,
                    "pm2_5": 5.2,
                    "pm10": 11.0,
                    "nitrogen_dioxide": 22.4,
                    "ozone": 46.0,
                }
            },
        )

    provider = AirQuality(51.512, -0.131)
    assert provider.key == AirQuality(51.51, -0.13).key
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        value = await provider.fetch(client)
    assert value.pm2_5 == 5.2
    assert value.us_aqi == 23
    assert value.time == datetime.fromtimestamp(1797631200, UTC)
    assert provider.simulated().sample(NOW) == provider.simulated().sample(NOW)


@pytest.mark.parametrize(
    ("index", "score", "description"),
    [
        ("EU", 0, "Good"),
        ("EU", 20, "Good"),
        ("EU", 21, "Fair"),
        ("EU", 60, "Moderate"),
        ("EU", 101, "Extremely poor"),
        ("US", 50, "Good"),
        ("US", 101, "Unhealthy for sensitive groups"),
        ("US", 300, "Very unhealthy"),
        ("US", 501, "Hazardous"),
        ("EU", None, "--"),
    ],
)
def test_index_labels(index: str, score: int | None, description: str) -> None:
    assert band(index, score) == description


@pytest.mark.asyncio
async def test_missing_settings_and_per_display_location() -> None:
    with pytest.raises(ValidationError):
        AirQualityConfig(latitude=1)
    missing = AppTester(AirQualityApp(AirQualityConfig()), NOW)
    await missing.start()
    assert not missing.subscriptions
    assert missing.app.state()["aqi"] is None
    assert missing.render(64, 32).image.getbbox()
    app = AirQualityApp(AirQualityConfig(latitude=40, longitude=-2, index="US"))
    tester = AppTester(app, NOW, PREFS, data={AirQuality.id: AirReading(time=NOW, us_aqi=74)})
    await tester.start()
    sub = tester.subscriptions[AirQuality.id]
    assert sub.provider.key == AirQuality(40, -2).key
    assert app.state()["location"] != "London"
    assert app.state()["aqi"] == 74
    assert app.state()["pm2_5"] is None
    assert app.state()["estimated"] is True
    assert app.next_change(
        tester.render_context(792, 272, profile=RenderProfile.EINK)
    ) == NOW + timedelta(minutes=30)
    await tester.stop()
    assert sub.closed


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("width", "height", "profile"),
    [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (64, 64, RenderProfile.MATRIX),
        (792, 272, RenderProfile.EINK),
        (272, 792, RenderProfile.EINK),
        (800, 480, RenderProfile.COLOUR),
        (240, 536, RenderProfile.COLOUR),
    ],
)
async def test_golden(width: int, height: int, profile: RenderProfile, tmp_path: Path) -> None:
    value = AirQuality(51.51, -0.13).simulated().sample(NOW)
    app = AirQualityApp(AirQualityConfig())
    tester = AppTester(app, NOW, PREFS, data={AirQuality.id: snapshot(value, NOW, simulated=True)})
    await tester.start()
    assert app.state()["simulated"]
    assert app.state()["location"] == "London"
    canvas = tester.render(width, height, profile=profile)
    if profile is RenderProfile.EINK:
        assert {c for _, c in canvas.image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
    assert_golden(canvas.image, f"air_quality_{width}x{height}_{profile.value}", tmp_path)


@pytest.mark.asyncio
async def test_missing_reading_and_stale_badge(tmp_path: Path) -> None:
    app = AirQualityApp(AirQualityConfig())
    value = AirReading(time=NOW)
    tester = AppTester(
        app, NOW, PREFS, data={AirQuality.id: snapshot(value, NOW - timedelta(hours=2))}
    )
    await tester.start()
    assert app.state()["band"] == "--"
    assert app.state()["aqi"] is None
    assert app.state()["stale"]
    assert_golden(tester.render(64, 32).image, "air_quality_stale", tmp_path)
    tester.subscriptions[AirQuality.id].set(ValueError("fetch failed"))
    assert_golden(tester.render(128, 64).image, "air_quality_error", tmp_path)
    tester.subscriptions[AirQuality.id].set(None)
    assert_golden(tester.render(128, 64).image, "air_quality_waiting", tmp_path)
    await tester.stop()
    assert_golden(tester.render(128, 64).image, "air_quality_unconfigured", tmp_path)
