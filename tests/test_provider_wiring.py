"""Providers reach apps through the engine (AppContext) and the API reports them."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.apps.weather import WeatherApp
from pixelhub.engine import AppServices, DisplayView, Engine
from pixelhub.providers import ProviderManager, ProviderState
from pixelhub.registry import build_registry
from pixelhub.sdk import (
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    Location,
    NoConfig,
    Preferences,
    RenderContext,
    RenderProfile,
)
from tests.apiclient import hub_of, running
from tests.fakes import FakeClock, RecordingSink, settle

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.config import BootConfig

LONDON = Preferences(location=Location("London", 51.51, -0.13))


class SecretReader(AppPlugin[NoConfig]):
    manifest = AppManifest(id="secretreader", name="Secret reader", version="1.0.0")
    seen: list[str | None] = []  # noqa: RUF012 - test probe

    async def start(self, ctx: AppContext) -> None:
        self.seen.append(ctx.secret("demo.key"))

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        canvas.pixel(0, 0, (1, 1, 1))


async def test_apps_subscribe_through_the_engine_and_leftovers_are_closed() -> None:
    clock = FakeClock()
    providers = ProviderManager(clock=clock, simulate=True)
    registry = build_registry([WeatherApp])
    secrets: dict[str, str] = {}
    engine = Engine(
        registry, clock=clock, preferences=LONDON, services=AppServices(providers, secrets.get)
    )
    providers.start()
    sink = RecordingSink()
    attachment = engine.attach("weather", 128, 64, sink)
    await settle()
    [key] = engine.provider_keys("weather")
    assert key.provider_id == "open-meteo"
    assert key.params == (51.51, -0.13)
    status = providers.status(key)
    assert status is not None
    assert status.state is ProviderState.OK
    assert status.source == "simulated"
    assert sink.frames
    plugin = registry.get("weather").plugin
    assert plugin.state()["simulated"] is True
    assert plugin.state()["current"] is not None

    # A new location restarts running apps so they subscribe for the new place.
    engine.set_preferences(Preferences(location=Location("Paris", 48.86, 2.35)))
    await engine.restart_running()
    await settle()
    assert [k.params for k in engine.provider_keys("weather")] == [(48.86, 2.35)]
    old = providers.status(key)
    assert old is not None
    assert old.subscribers == 0

    await engine.detach(attachment)
    [current] = engine.provider_keys("weather")
    after = providers.status(current)
    assert after is not None
    assert after.state is ProviderState.IDLE
    await engine.shutdown()
    await providers.aclose()


async def test_secrets_reach_start_only_through_the_context() -> None:
    clock = FakeClock()
    engine = Engine(
        build_registry([SecretReader]),
        clock=clock,
        services=AppServices(None, {"demo.key": "s3cret"}.get),
    )
    attachment = engine.attach("secretreader", 32, 16, RecordingSink())
    await settle()
    assert SecretReader.seen == ["s3cret"]
    await engine.detach(attachment)
    await engine.shutdown()


@pytest.fixture
def boot(make_boot: Callable[..., BootConfig]) -> BootConfig:
    return make_boot()


def test_data_settings_and_provider_status_api(boot: BootConfig) -> None:
    with running(boot) as client:
        assert client.get("/api/settings/data").json() == {"simulate": False, "providers": {}}
        body = {"simulate": True, "providers": {"aviationweather": "live"}}
        response = client.put("/api/settings/data", json=body)
        assert response.status_code == 200, response.text
        bad = client.put("/api/settings/data", json={"simulate": True, "providers": {"x": "maybe"}})
        assert bad.status_code == 422
        general = {"location": {"name": "London", "latitude": 51.51, "longitude": -0.13}}
        assert client.put("/api/settings/general", json=general).status_code == 200
        assert client.get("/api/display/frame.png?app=weather").status_code == 200

        listing = client.get("/api/providers").json()
        assert listing["simulate"] is True
        by_id: dict[str, Any] = {p["id"]: p for p in listing["providers"]}
        assert set(by_id) == {
            "adsb-lol",
            "adsb-receiver",
            "adsbexchange",
            "opensky",
            "celestrak",
            "aprs-is",
            "aprs-kiss",
            "meshtastic-mqtt",
            "meshcore-mqtt",
            "open-meteo",
            "aviationweather",
            "noaa-swpc",
            "jolpica",
            "openf1",
            "openf1-cars",
            "openf1-live",
            "sim-bridge",
            "vatsim",
            "aerodatabox",
            "raildata-ldb",
            "tfl-status",
            "tfl-arrivals",
            "mqtt",
            "homeassistant",
            "custom-http",
            "custom-rss",
            "custom-file",
            "webhook",
            "push",
        }
        assert by_id["aviationweather"] == {
            "id": "aviationweather",
            "mode": "live",
            "simulated": False,
            "apps": ["metar", "aircraft"],
            "entries": [],
        }
        weather = by_id["open-meteo"]
        assert weather["simulated"] is True
        assert weather["apps"] == ["weather"]
        [entry] = weather["entries"]
        assert entry["source"] == "simulated"
        assert entry["key"] == "open-meteo(51.51, -0.13)"

        app = client.get("/api/apps/weather").json()
        assert app["manifest"]["category"] == "weather"
        assert app["manifest"]["attribution"].startswith("Weather data by Open-Meteo")
        assert [p["provider_id"] for p in app["providers"]] == ["open-meteo"]
        health = client.get("/api/health").json()
        assert health["provider_errors"] == []
        backup = client.get("/api/settings/backup").json()
        assert backup["data"] == body
        assert hub_of(client).providers.is_simulated("noaa-swpc")

    with running(boot, logged_in=False) as anonymous:
        assert anonymous.get("/api/providers").status_code == 401


def test_new_data_requests_a_render() -> None:
    from datetime import UTC, datetime  # noqa: PLC0415

    from tests.providers.fakes import ExampleWeather, Reading  # noqa: PLC0415

    renders: list[int] = []
    callbacks: list[Any] = []

    def subscribe(_provider: Any, on_change: Any) -> Any:
        callbacks.append(on_change)
        return object()

    ctx = AppContext(
        datetime(2026, 1, 1, tzinfo=UTC),
        Preferences(),
        lambda: renders.append(1),
        subscribe,
        required_providers=("example-weather",),
    )
    ctx.subscribe(ExampleWeather(1, 2))
    ctx.subscribe(ExampleWeather(3, 4), render_on_change=False)
    callbacks[0](Reading(temperature_c=1, condition="x"))
    assert renders == [1]
    assert callbacks[1] is None


async def test_removing_display_during_app_start_releases_its_provider() -> None:
    subscribed = asyncio.Event()
    stopped = asyncio.Event()

    class SlowWeather(WeatherApp):
        async def start(self, ctx: AppContext) -> None:
            await super().start(ctx)
            subscribed.set()
            await asyncio.Event().wait()

        async def stop(self) -> None:
            await super().stop()
            stopped.set()

    clock = FakeClock()
    providers = ProviderManager(clock=clock, simulate=True)
    registry = build_registry([SlowWeather])
    engine = Engine(registry, clock=clock, preferences=LONDON, services=AppServices(providers))
    providers.start()
    try:
        default = registry.get("weather")
        instance = engine.target_instance(
            "virt_12345678", default.with_config(default.plugin.config)
        )
        attachment = engine.attach_view(
            "weather",
            DisplayView(128, 64, RenderProfile.MATRIX),
            RecordingSink(),
            instance=instance,
        )
        await subscribed.wait()
        assert providers.statuses()[0].subscribers == 1
        await engine.detach(attachment)
        assert stopped.is_set()
        assert providers.statuses()[0].subscribers == 0
    finally:
        await engine.shutdown()
        await providers.aclose()
