"""Boot options: the few inputs needed before the store can be opened.

Everything else (display geometry, apps, rotation, location, credentials) is
kept in the SQLite store and edited in the web UI. Each option comes from its
command-line flag, else its environment variable, else the default:

=============  ======================  =========================================
Flag           Environment             Default
=============  ======================  =========================================
``--host``     ``PIXELHUB_HOST``       ``127.0.0.1`` (this machine only)
``--port``     ``PIXELHUB_PORT``       ``8080``
``--data-dir`` ``PIXELHUB_DATA_DIR``   per-user data directory (``default_data_dir``)
=============  ======================  =========================================

``PIXELHUB_FIXED_TIME`` (ISO 8601 with offset) freezes the clock; it exists for
end-to-end tests and demos only.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

ENV_HOST = "PIXELHUB_HOST"
ENV_PORT = "PIXELHUB_PORT"
ENV_DATA_DIR = "PIXELHUB_DATA_DIR"
ENV_FIXED_TIME = "PIXELHUB_FIXED_TIME"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080
MAX_PORT = 65535


class ConfigError(Exception):
    """A boot option is invalid."""


def default_data_dir(environ: Mapping[str, str] | None = None) -> Path:
    """The per-user data directory for this platform.

    Linux and other Unixes: ``$XDG_DATA_HOME/pixelhub`` or ``~/.local/share/pixelhub``;
    macOS: ``~/Library/Application Support/PixelHub``; Windows:
    ``%LOCALAPPDATA%\\PixelHub``. A system service passes ``--data-dir`` instead
    (e.g. ``/var/lib/pixelhub``).
    """
    env = os.environ if environ is None else environ
    if sys.platform == "win32" and env.get("LOCALAPPDATA"):
        return Path(env["LOCALAPPDATA"]) / "PixelHub"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "PixelHub"
    xdg = env.get("XDG_DATA_HOME")
    return (Path(xdg) if xdg else Path.home() / ".local" / "share") / "pixelhub"


@dataclass(frozen=True, slots=True)
class BootConfig:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    data_dir: Path = Path()
    fixed_time: datetime | None = None
    """Testing and demos only: the clock stands still at this time."""

    @property
    def plugin_dir(self) -> Path:
        """Trusted local plugins are loaded from here by convention."""
        return self.data_dir / "plugins"


def parse_port(value: str) -> int:
    try:
        port = int(value)
    except ValueError as exc:
        raise ConfigError(f"port must be an integer, got {value!r}") from exc
    if not 1 <= port <= MAX_PORT:
        raise ConfigError(f"port must be 1..{MAX_PORT}, got {port}")
    return port


def parse_aware_datetime(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ConfigError(f"not an ISO 8601 time: {value!r}") from exc
    if parsed.tzinfo is None:
        raise ConfigError(f"time needs a UTC offset or 'Z': {value!r}")
    return parsed


def resolve_boot_config(
    *,
    host: str | None = None,
    port: int | None = None,
    data_dir: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> BootConfig:
    """Combine flags (the arguments) with the environment; raises ``ConfigError``."""
    env = os.environ if environ is None else environ
    resolved_host = host or env.get(ENV_HOST) or DEFAULT_HOST
    if port is None:
        raw_port = env.get(ENV_PORT)
        port = parse_port(raw_port) if raw_port else DEFAULT_PORT
    if data_dir is None:
        raw_dir = env.get(ENV_DATA_DIR)
        data_dir = Path(raw_dir) if raw_dir else default_data_dir(env)
    raw_time = env.get(ENV_FIXED_TIME)
    fixed_time = parse_aware_datetime(raw_time) if raw_time else None
    return BootConfig(
        host=resolved_host,
        port=port,
        data_dir=data_dir.expanduser(),
        fixed_time=fixed_time,
    )
