from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from pixelhub.config import ConfigError, default_data_dir, resolve_boot_config


def test_defaults() -> None:
    boot = resolve_boot_config(environ={})
    assert (boot.host, boot.port, boot.fixed_time) == ("127.0.0.1", 8080, None)
    assert boot.data_dir == default_data_dir({})
    assert boot.plugin_dir == boot.data_dir / "plugins"


def test_environment_then_flags_win() -> None:
    env = {
        "PIXELHUB_HOST": "0.0.0.0",  # noqa: S104
        "PIXELHUB_PORT": "9000",
        "PIXELHUB_DATA_DIR": "/srv/ph",
        "PIXELHUB_FIXED_TIME": "2026-11-28T09:41:00Z",
    }
    boot = resolve_boot_config(environ=env)
    assert (boot.host, boot.port, boot.data_dir) == ("0.0.0.0", 9000, Path("/srv/ph"))  # noqa: S104
    assert boot.fixed_time == datetime(2026, 11, 28, 9, 41, tzinfo=UTC)
    flags = resolve_boot_config(host="::1", port=9100, data_dir=Path("/x"), environ=env)
    assert (flags.host, flags.port, flags.data_dir) == ("::1", 9100, Path("/x"))


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"PIXELHUB_PORT": "eighty"}, "port must be an integer"),
        ({"PIXELHUB_PORT": "70000"}, "port must be 1..65535"),
        ({"PIXELHUB_FIXED_TIME": "2026-11-28T09:41:00"}, "needs a UTC offset"),
        ({"PIXELHUB_FIXED_TIME": "soon"}, "not an ISO 8601 time"),
    ],
)
def test_invalid_values(env: dict[str, str], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        resolve_boot_config(environ=env)


@pytest.mark.skipif(sys.platform in ("win32", "darwin"), reason="XDG layout")
def test_default_data_dir_follows_xdg() -> None:
    assert default_data_dir({"XDG_DATA_HOME": "/data"}) == Path("/data/pixelhub")
    assert default_data_dir({}) == Path.home() / ".local" / "share" / "pixelhub"
