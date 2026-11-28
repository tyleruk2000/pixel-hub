from __future__ import annotations

import textwrap
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.apps import BUILTIN_APPS
from pixelhub.config import ConfigError
from pixelhub.registry import (
    BUILTIN_SOURCE,
    PluginError,
    UnknownAppError,
    build_registry,
    validate_plugin_class,
)
from pixelhub.sdk import AppPlugin, NoConfig
from tests.fakes import StaticApp, manifest

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pixelhub.config import Settings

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


def test_builtins(make_settings: Callable[..., Settings]) -> None:
    registry = build_registry(make_settings(), BUILTIN_APPS)
    assert [app.manifest.id for app in registry] == ["clock", "testpattern"]
    assert all(app.source == BUILTIN_SOURCE for app in registry)
    assert "clock" in registry
    assert registry.problems == []
    with pytest.raises(UnknownAppError, match="nope"):
        registry.get("nope")


def test_app_config_is_validated_and_passed(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(apps={"clock": {"hour_format": 12, "color": "green"}})
    clock = build_registry(settings, BUILTIN_APPS).get("clock").plugin
    assert clock.config.hour_format == 12
    assert clock.config.color == (0, 255, 0)


def test_invalid_app_config_is_fatal(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(apps={"clock": {"timezone": "Mars/Olympus"}})
    with pytest.raises(ConfigError, match=r"app 'clock'.*\n.*timezone.*Mars/Olympus"):
        build_registry(settings, BUILTIN_APPS)


def test_unknown_app_config_and_default_app_are_fatal(
    make_settings: Callable[..., Settings],
) -> None:
    with pytest.raises(ConfigError, match="not installed: clcok"):
        build_registry(make_settings(apps={"clcok": {}}), BUILTIN_APPS)
    with pytest.raises(ConfigError, match="default_app 'weather' is not installed"):
        build_registry(make_settings(default_app="weather"), BUILTIN_APPS)


def test_local_plugins_file_and_package(
    tmp_path: Path, make_settings: Callable[..., Settings]
) -> None:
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
    settings = make_settings(plugin_dirs=[plugins], apps={"hello": {"greeting": "hey"}})
    registry = build_registry(settings, BUILTIN_APPS)
    assert registry.problems == []
    hello = registry.get("hello")
    assert hello.source == str(plugins / "hello.py")
    assert hello.plugin.config.greeting == "hey"
    assert hello.config_schema()["properties"]["greeting"]["default"] == "hi"
    assert "fancy" in registry


def test_broken_local_plugins_are_reported_and_skipped(
    tmp_path: Path, make_settings: Callable[..., Settings], caplog: pytest.LogCaptureFixture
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
        GOOD_PLUGIN.format(app_id="weather").replace(
            'version="0.1.0"', 'version="0.1.0", required_providers=("openmeteo",)'
        ),
    )
    settings = make_settings(plugin_dirs=[plugins, tmp_path / "missing"], apps={"maybe-broken": {}})
    registry = build_registry(settings, BUILTIN_APPS)
    assert sorted(registry.apps) == ["clock", "okay", "testpattern"]
    messages = {p.source.rsplit("/", 1)[-1]: p.message for p in registry.problems}
    assert "SyntaxError" in messages["a_syntax.py"]
    assert "must define PLUGIN" in messages["b_noplugin.py"]
    assert "not an AppPlugin subclass" in messages["c_notaclass.py"]
    assert "already provided by builtin" in messages["d_dupe.py"]
    assert "missing dependency" in messages["e_raises.py"]
    assert "unavailable providers: openmeteo" in messages["g_provider.py"]
    assert "does not exist" in messages["missing"]
    assert "maybe-broken" in messages["config"]  # downgraded to a problem: may be a broken plugin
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


def test_broken_builtin_is_fatal(make_settings: Callable[..., Settings]) -> None:
    with pytest.raises(PluginError, match="duplicate built-in"):
        build_registry(make_settings(default_app="static"), [StaticApp, StaticApp])
