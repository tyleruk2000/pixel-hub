from __future__ import annotations

import textwrap
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.apps import BUILTIN_APPS
from pixelhub.apps.alert import AlertApp
from pixelhub.registry import (
    BUILTIN_SOURCE,
    PluginError,
    UnknownAppError,
    build_registry,
    validate_plugin_class,
)
from pixelhub.sdk import AppPlugin, NoConfig
from tests.fakes import StaticApp, manifest

BUILTIN_IDS = {cls.manifest.id for cls in BUILTIN_APPS}

if TYPE_CHECKING:
    from pathlib import Path

GOOD_PLUGIN = """
from pydantic import BaseModel
from pixelhub.sdk import AppManifest, AppPlugin

class Config(BaseModel):
    greeting: str = "hi"

class Hello(AppPlugin[Config]):
    manifest = AppManifest(id="{app_id}", name="Hello", version="0.1.0")
    Config = Config

    def render(self, canvas, ctx):
        canvas.pixel(0, 0, (255, 255, 255))

PLUGIN = Hello
"""


def write_plugin(directory: Path, name: str, source: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(textwrap.dedent(source), encoding="utf-8")
    return path


def test_builtins() -> None:
    registry = build_registry(BUILTIN_APPS)
    assert [app.manifest.id for app in registry] == [
        "clock",
        "world_clocks",
        "word_clock",
        "time_progress",
        "agenda",
        "countdown",
        "timers",
        "message",
        "sun_moon",
        "weather",
        "air_quality",
        "tiles",
        "feed",
        "ai_usage",
        "markets",
        "music",
        "radio_activity",
        "forza",
        "fitness",
        "space",
        "mountains",
        "wake",
        "energy",
        "infrastructure",
        "uptime",
        "metar",
        "aircraft",
        "airport_board",
        "hf-conditions",
        "satellites",
        "aprs",
        "meshtastic",
        "meshcore",
        "uk_rail",
        "tfl",
        "gtfs",
        "f1",
        "iracing",
        "flightsim",
        "animations",
        "living_city",
        "pets",
        "aquarium",
        "pixel_studio",
        "valley",
        "newspaper",
        "journey",
        "weather_radar",
        "marine_radar",
        "sports",
        "gaming",
        "pc_telemetry",
        "media_centre",
        "household",
        "testpattern",
    ]
    assert all(app.source == BUILTIN_SOURCE for app in registry)
    assert "clock" in registry
    assert registry.problems == []
    assert registry.get("clock").module == "pixelhub.apps.clock"
    with pytest.raises(UnknownAppError, match="nope"):
        registry.get("nope")


def test_stored_config_is_validated_and_passed() -> None:
    registry = build_registry(
        BUILTIN_APPS,
        configs={"clock": {"hour_format": 12, "color": "green"}, "uninstalled": {"x": 1}},
    )
    clock = registry.get("clock").plugin
    assert clock.config.hour_format == 12
    assert clock.config.color == (0, 255, 0)
    assert registry.problems == []  # config for an app that is not installed stays stored


def test_invalid_stored_config_falls_back_to_defaults() -> None:
    registry = build_registry(BUILTIN_APPS, configs={"clock": {"timezone": "Mars/Olympus"}})
    assert registry.get("clock").plugin.config.timezone is None
    [problem] = registry.problems
    assert problem.source == "config"
    assert "Mars/Olympus" in problem.message


def test_reconfigure_and_system_apps() -> None:
    alert = AlertApp(NoConfig())
    registry = build_registry(BUILTIN_APPS, system=[alert])
    assert [a.manifest.id for a in registry] == [cls.manifest.id for cls in BUILTIN_APPS]
    assert registry.resolve("alert").plugin is alert
    with pytest.raises(UnknownAppError):
        registry.get("alert")
    clock = registry.get("clock")
    updated = clock.with_config(clock.validate_config({"show_seconds": True}))
    registry.replace(updated)
    assert registry.get("clock").plugin.config.show_seconds
    with pytest.raises(PluginError, match="clash"):
        build_registry([*BUILTIN_APPS, StaticApp], system=[StaticApp(NoConfig())])


def test_local_plugins_file_and_package(tmp_path: Path) -> None:
    plugins = tmp_path / "plugins"
    write_plugin(plugins, "hello.py", GOOD_PLUGIN.format(app_id="hello"))
    package = plugins / "fancy"
    write_plugin(package, "helpers.py", "COLOR = (1, 2, 3)\n")
    write_plugin(
        package,
        "__init__.py",
        GOOD_PLUGIN.format(app_id="fancy").replace(
            "from pixelhub.sdk", "from .helpers import COLOR\nfrom pixelhub.sdk"
        ),
    )
    write_plugin(plugins, "_private.py", "raise RuntimeError('never imported')\n")
    write_plugin(plugins, "notes.txt", "ignored\n")
    registry = build_registry(
        BUILTIN_APPS, plugin_dir=plugins, configs={"hello": {"greeting": "hey"}}
    )
    assert registry.problems == []
    hello = registry.get("hello")
    assert hello.source == str(plugins / "hello.py")
    assert hello.plugin.config.greeting == "hey"
    assert hello.config_schema()["properties"]["greeting"]["default"] == "hi"
    assert "fancy" in registry


def test_missing_plugin_dir_is_fine(tmp_path: Path) -> None:
    assert build_registry(BUILTIN_APPS, plugin_dir=tmp_path / "missing").problems == []


def test_broken_local_plugins_are_reported_and_skipped(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    plugins = tmp_path / "plugins"
    write_plugin(plugins, "a_syntax.py", "def broken(:\n")
    write_plugin(plugins, "b_noplugin.py", "X = 1\n")
    write_plugin(plugins, "c_notaclass.py", "PLUGIN = 42\n")
    write_plugin(plugins, "d_dupe.py", GOOD_PLUGIN.format(app_id="clock"))
    write_plugin(plugins, "e_raises.py", "raise ImportError('missing dependency')\n")
    write_plugin(plugins, "f_ok.py", GOOD_PLUGIN.format(app_id="okay"))
    write_plugin(
        plugins,
        "g_provider.py",
        GOOD_PLUGIN.format(app_id="rainfall").replace(
            'version="0.1.0"', 'version="0.1.0", required_providers=("openmeteo",)'
        ),
    )
    registry = build_registry(BUILTIN_APPS, plugin_dir=plugins)
    assert sorted(set(registry.apps) - BUILTIN_IDS) == ["okay", "rainfall"]
    messages = {p.source.rsplit("/", 1)[-1]: p.message for p in registry.problems}
    assert "SyntaxError" in messages["a_syntax.py"]
    assert "must define PLUGIN" in messages["b_noplugin.py"]
    assert "not an AppPlugin subclass" in messages["c_notaclass.py"]
    assert "already provided by builtin" in messages["d_dupe.py"]
    assert "missing dependency" in messages["e_raises.py"]
    assert "g_provider.py" not in messages  # providers are available since Phase 4
    assert registry.apps["rainfall"].manifest.required_providers == ("openmeteo",)
    assert "plugin" in caplog.text


class _Abstract(AppPlugin[NoConfig]):
    manifest = manifest("abstract")


class _NoManifest(AppPlugin[NoConfig]):
    def render(self, canvas: Any, ctx: Any) -> None:
        pass


class _BadConfig(StaticApp):
    Config = dict  # type: ignore[assignment]


@pytest.mark.parametrize(
    ("candidate", "message"),
    [
        (object, "not an AppPlugin subclass"),
        (_Abstract, "does not implement: render"),
        (_NoManifest, "manifest must be an AppManifest"),
        (_BadConfig, "Config must be a pydantic BaseModel"),
    ],
)
def test_validate_plugin_class(candidate: object, message: str) -> None:
    with pytest.raises(PluginError, match=message):
        validate_plugin_class(candidate)


def test_broken_builtin_is_fatal() -> None:
    with pytest.raises(PluginError, match="duplicate built-in"):
        build_registry([StaticApp, StaticApp])
