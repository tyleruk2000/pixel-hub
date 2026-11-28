from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from pixelhub.config import ConfigError, Settings, load_settings, resolve_config_path

TOML = """
default_app = "testpattern"

[server]
host = "0.0.0.0"
port = 9000

[display]
width = 64
height = 32

[apps.clock]
timezone = "Europe/London"
"""


def write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_defaults() -> None:
    settings = load_settings()
    assert settings.server.host == "127.0.0.1"
    assert settings.server.port == 8080
    assert (settings.display.width, settings.display.height, settings.display.brightness) == (
        128,
        64,
        100,
    )
    assert settings.default_app == "clock"
    assert settings.apps == {}
    assert settings.plugin_dirs == []
    assert settings.fixed_time is None
    assert settings.data_dir.name == "pixelhub"


def test_toml_file_overrides_defaults(tmp_path: Path) -> None:
    settings = load_settings(write(tmp_path / "custom.toml", TOML))
    assert settings.server.host == "0.0.0.0"  # noqa: S104
    assert settings.server.port == 9000
    assert (settings.display.width, settings.display.height) == (64, 32)
    assert settings.display.brightness == 100  # untouched default
    assert settings.default_app == "testpattern"
    assert settings.apps == {"clock": {"timezone": "Europe/London"}}


def test_env_overrides_toml_per_nested_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PIXELHUB_SERVER__PORT", "9100")
    monkeypatch.setenv("PIXELHUB_DISPLAY__BRIGHTNESS", "40")
    monkeypatch.setenv("PIXELHUB_DEFAULT_APP", "clock")
    settings = load_settings(write(tmp_path / "custom.toml", TOML))
    assert settings.server.port == 9100
    assert settings.server.host == "0.0.0.0"  # noqa: S104 - still from TOML
    assert settings.display.brightness == 40
    assert settings.display.width == 64
    assert settings.default_app == "clock"


def test_env_sets_app_config_and_fixed_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PIXELHUB_APPS__CLOCK__TIMEZONE", "Asia/Tokyo")
    monkeypatch.setenv("PIXELHUB_FIXED_TIME", "2026-11-28T09:41:00Z")
    monkeypatch.setenv("PIXELHUB_PLUGIN_DIRS", '["/opt/pixelhub/plugins"]')
    settings = load_settings()
    assert settings.apps == {"clock": {"timezone": "Asia/Tokyo"}}
    assert settings.fixed_time == datetime(2026, 11, 28, 9, 41, tzinfo=UTC)
    assert settings.plugin_dirs == [Path("/opt/pixelhub/plugins")]


def test_env_app_values_are_json_decoded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PIXELHUB_APPS__CLOCK__HOUR_FORMAT", "12")
    monkeypatch.setenv("PIXELHUB_APPS__CLOCK__SHOW_SECONDS", "true")
    monkeypatch.setenv("PIXELHUB_APPS__CLOCK__COLOR", "#ffb000")
    monkeypatch.setenv("PIXELHUB_APPS__TESTPATTERN__CYCLE", '["red", "blue"]')
    settings = load_settings()
    assert settings.apps == {
        "clock": {"hour_format": 12, "show_seconds": True, "color": "#ffb000"},
        "testpattern": {"cycle": ["red", "blue"]},
    }


def test_config_path_resolution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert resolve_config_path(None) is None
    local = write(tmp_path / "pixelhub.toml", "[server]\nport = 9200\n")
    assert resolve_config_path(None) == Path("pixelhub.toml")
    assert load_settings().server.port == 9200
    other = write(tmp_path / "other.toml", "[server]\nport = 9300\n")
    monkeypatch.setenv("PIXELHUB_CONFIG", str(other))
    assert load_settings().server.port == 9300
    assert load_settings(local).server.port == 9200  # explicit --config wins


@pytest.mark.parametrize(
    ("text", "env", "message"),
    [
        ("[display]\nwidth = 4\n", {}, "display.width"),
        ("[display]\nbrightness = 101\n", {}, "display.brightness"),
        ("[server]\nport = 0\n", {}, "server.port"),
        ("colour = 'red'\n", {}, "colour"),
        ("[display]\nwidht = 64\n", {}, "display.widht"),
        ("default_app = 'Not A Slug'\n", {}, "default_app"),
        ("", {"PIXELHUB_FIXED_TIME": "2026-11-28T09:41:00"}, "fixed_time"),
        ("", {"PIXELHUB_SERVER__PORT": "eighty"}, "server.port"),
    ],
)
def test_invalid_config_is_a_clear_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str, env: dict[str, str], message: str
) -> None:
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(ConfigError, match="invalid configuration") as info:
        load_settings(write(tmp_path / "bad.toml", text))
    assert message in str(info.value)


def test_unreadable_files(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_settings(tmp_path / "missing.toml")
    with pytest.raises(ConfigError, match="cannot read"):
        load_settings(write(tmp_path / "broken.toml", "[server\n"))


def test_settings_type_is_exported() -> None:
    assert isinstance(load_settings(), Settings)
