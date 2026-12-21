"""Switch source modes on an isolated hub without creating any credentials."""

from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from pixelhub.apps import BUILTIN_APPS
from pixelhub.config import BootConfig
from pixelhub.core.hub import open_hub
from pixelhub.devices.targets import ShowApp
from pixelhub.providers.adsb import AdsbExchangeTraffic
from pixelhub.providers.aerodatabox import AeroDataBoxFids
from pixelhub.providers.f1.openf1 import OpenF1AuthError, OpenF1Live
from pixelhub.providers.raildata import RailBoardError, RailDataBoard
from pixelhub.samples import SAMPLE_CONFIGS
from pixelhub.settings import DataSettings, GeneralSettings, Location
from tests.fakes import FakeClock, settle
from tests.test_airport_board import airport
from tests.test_app_catalogue import has_simulation_marker


async def test_rail_simulation_follows_mode_on_running_displays(tmp_path: Path) -> None:
    hub = open_hub(BootConfig(data_dir=tmp_path), builtins=BUILTIN_APPS, clock=FakeClock())
    await hub.start()
    try:
        await hub.set_app_config("uk_rail", {"stations": ["KGX"]})
        await hub.engine.keep_running(("uk_rail",))
        display = await hub.devices.create_virtual("led-128x64", "Hallway")
        await hub.devices.set_app_config(display.id, "uk_rail", {"stations": ["WNT"]})
        await hub.devices.update(
            display.id, name=None, group=None, settings=None, assignment=ShowApp(app="uk_rail")
        )
        await settle(80)
        shared = hub.app("uk_rail").plugin
        local = hub.target_app_runtime(display.id, "uk_rail")[0].app.plugin
        for plugin in shared, local:
            assert plugin.state()["problem"] == "NO KEY"

        for settings in (
            DataSettings(simulate=True),
            DataSettings(providers={"raildata-ldb": "simulated"}),
        ):
            await hub.set_data(settings)
            await settle(80)
            await hub.providers.wait_for_data(2)
            for plugin, station in ((shared, "KGX"), (local, "WNT")):
                state = plugin.state()
                assert state["problem"] is None, station
                assert state["stations"][0]["crs"] == station
                assert state["stations"][0]["simulated"]
                assert state["stations"][0]["services"]
            await hub.set_data(DataSettings(simulate=True, providers={"raildata-ldb": "live"}))
            await settle(80)
            for plugin in shared, local:
                assert plugin.state()["problem"] == "NO KEY"
                assert not plugin.state()["stations"]
    finally:
        await hub.stop()


async def test_missing_credentials_never_reach_transport() -> None:
    def unexpected(_request: httpx.Request) -> httpx.Response:
        pytest.fail("Missing credentials must be detected before any request")

    async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected)) as client:
        with pytest.raises(ValueError, match="key"):
            await AdsbExchangeTraffic(51, 0, 10, api_key=None).fetch(client)
        with pytest.raises(ValueError, match="key"):
            await AeroDataBoxFids(
                airport("EGLL"), api_key=None, gateway="direct", refresh=timedelta(hours=4)
            ).fetch(client)
        with pytest.raises(OpenF1AuthError, match="login"):
            await OpenF1Live(None, None).fetch(client)
        with pytest.raises(RailBoardError, match="key"):
            await RailDataBoard(
                "WNT", api_key=None, transport=httpx.MockTransport(unexpected)
            ).fetch(client)


async def test_unconfigured_apps_follow_global_mode(tmp_path: Path) -> None:
    apps = ("ai_usage", "fitness", "marine_radar", "journey", "mountains", "sports")
    hub = open_hub(BootConfig(data_dir=tmp_path), builtins=BUILTIN_APPS, clock=FakeClock())
    await hub.start()
    try:
        await hub.engine.keep_running(apps)
        for simulate in (True, False, True):
            await hub.set_data(DataSettings(simulate=simulate))
            for app in apps:
                assert has_simulation_marker(hub.app(app).plugin.state()) == simulate, app
    finally:
        await hub.stop()


async def test_keyed_source_options_need_no_secrets_in_simulation(tmp_path: Path) -> None:
    hub = open_hub(BootConfig(data_dir=tmp_path), builtins=BUILTIN_APPS, clock=FakeClock())
    await hub.start()
    try:
        await hub.set_data(DataSettings(simulate=True))
        await hub.set_general(
            GeneralSettings(location=Location(name="London", latitude=51.5, longitude=-0.13))
        )
        configs: dict[str, dict[str, object]] = {
            "music": {"source": "push", "push_key": "music"},
            "gaming": {"source": "steam"},
            "pc_telemetry": {"source": "push"},
            "media_centre": {"source": "jellyfin", "latest": True},
            "aircraft": {"source": "adsbexchange-paid"},
            "airport_board": {"schedule_source": "aerodatabox-paid", "live_source": "off"},
            "f1": {"live_timing": True},
        }
        for app, config in configs.items():
            await hub.set_app_config(app, config)
        await hub.engine.keep_running(tuple(configs))
        await hub.providers.wait_for_data(3)
        for app in configs:
            plugin = hub.app(app).plugin
            assert plugin.health().status == "ok", app
            assert has_simulation_marker(plugin.state()), app
        assert all(s.source == "simulated" for s in hub.providers.statuses())
        assert {"adsbexchange", "aerodatabox", "openf1-live"} <= {
            s.provider_id for s in hub.providers.statuses()
        }
    finally:
        await hub.stop()


async def test_all_app_settings_save_and_restore_inheritance_offline(tmp_path: Path) -> None:
    hub = open_hub(BootConfig(data_dir=tmp_path), builtins=BUILTIN_APPS, clock=FakeClock())
    await hub.start()
    try:
        await hub.set_data(DataSettings(simulate=True))
        display = await hub.devices.create_virtual("led-128x64", "Lab")
        for cls in BUILTIN_APPS:
            app_id = cls.manifest.id
            shared = hub.app(app_id).plugin
            original = shared.config.model_dump(mode="json")
            await hub.devices.set_app_config(
                display.id, app_id, SAMPLE_CONFIGS.get(app_id, original)
            )
            local, inherited = hub.target_app_runtime(display.id, app_id)
            assert not inherited, app_id
            assert local.app.plugin is not shared, app_id
            assert shared.config.model_dump(mode="json") == original, app_id
            await hub.devices.set_app_config(display.id, app_id, None)
            restored, inherited = hub.target_app_runtime(display.id, app_id)
            assert inherited, app_id
            assert restored.app.plugin is shared, app_id
    finally:
        await hub.stop()


async def test_simulated_bridges_cannot_take_over_displays(tmp_path: Path) -> None:
    clock = FakeClock()
    hub = open_hub(BootConfig(data_dir=tmp_path), builtins=BUILTIN_APPS, clock=clock)
    await hub.start()
    try:
        await hub.set_data(DataSettings(providers={"sim-bridge": "simulated"}))
        await hub.engine.keep_running(("flightsim", "iracing"))
        display = await hub.devices.create_virtual("led-128x64", "Race")
        await hub.devices.set_app_config(display.id, "iracing", {"pages": ["dash"]})
        await hub.devices.update(
            display.id, name=None, group=None, settings=None, assignment=ShowApp(app="iracing")
        )
        await hub.providers.wait_for_data(2)
        for _ in range(20):
            await clock.advance(1)
        assert hub.target_app_runtime(display.id, "iracing")[0].app.plugin.state()["simulated"]
        assert hub.app("flightsim").plugin.state()["simulated"]
        assert [e.message for e in hub.events.recent() if e.kind == "automation"] == []
    finally:
        await hub.stop()
