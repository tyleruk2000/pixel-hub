"""Boot configuration: defaults < TOML file < ``PIXELHUB_*`` environment variables.

The TOML file is ``--config PATH``, else ``$PIXELHUB_CONFIG``, else ``./pixelhub.toml``
if it exists. Nested environment keys use ``__``, e.g. ``PIXELHUB_SERVER__PORT=9000``
or ``PIXELHUB_APPS__CLOCK__TIMEZONE=Europe/London``; app config values are
parsed as JSON when they are valid JSON (so ``12``, ``true`` and ``["a"]`` work).
"""

from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError
from pydantic_settings import (
    BaseSettings,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from pixelhub.sdk.manifest import APP_ID_PATTERN

ENV_PREFIX = "PIXELHUB_"
CONFIG_ENV = "PIXELHUB_CONFIG"
DEFAULT_CONFIG_FILE = Path("pixelhub.toml")
MIN_DISPLAY_SIZE = 8
MAX_DISPLAY_SIZE = 512


class ConfigError(Exception):
    """The configuration is missing, unreadable or invalid."""


def default_data_dir() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if os.name == "nt" and local_app_data:
        return Path(local_app_data) / "pixelhub"
    xdg = os.environ.get("XDG_DATA_HOME")
    return (Path(xdg) if xdg else Path.home() / ".local" / "share") / "pixelhub"


class ServerSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(default="127.0.0.1", min_length=1)
    port: int = Field(default=8080, ge=1, le=65535)


class DisplaySettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    width: int = Field(default=128, ge=MIN_DISPLAY_SIZE, le=MAX_DISPLAY_SIZE)
    height: int = Field(default=64, ge=MIN_DISPLAY_SIZE, le=MAX_DISPLAY_SIZE)
    brightness: int = Field(default=100, ge=0, le=100)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        env_nested_delimiter="__",
        extra="forbid",
    )

    server: ServerSettings = Field(default_factory=ServerSettings)
    display: DisplaySettings = Field(default_factory=DisplaySettings)
    data_dir: Path = Field(
        default_factory=default_data_dir,
        description="Where PixelHub keeps persistent data (used from Phase 2)",
    )
    default_app: str = Field(default="clock", pattern=APP_ID_PATTERN)
    apps: dict[str, dict[str, Any]] = Field(
        default_factory=dict, description="Per-app config, keyed by app id"
    )
    plugin_dirs: list[Path] = Field(
        default_factory=list,
        description="Directories of trusted local plugins. Plugins run unsandboxed.",
    )
    fixed_time: AwareDatetime | None = Field(
        default=None,
        description="Testing/demo only: freeze the clock at this ISO 8601 time",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Constructor arguments carry the TOML file, so they rank below the environment.
        del env_settings, dotenv_settings, file_secret_settings
        return (_AppConfigEnvSource(settings_cls), init_settings)


class _AppConfigEnvSource(EnvSettingsSource):
    """The standard env source, plus JSON decoding of ``PIXELHUB_APPS__<app>__<key>`` values.

    App configs are free-form dicts, so pydantic-settings leaves their env values as
    strings; decoding them lets ``...__HOUR_FORMAT=12`` or ``...__CYCLE='["red","blue"]'``
    work. A value that is not valid JSON (``Europe/London``) stays a string.
    """

    def __call__(self) -> dict[str, Any]:
        data = super().__call__()
        apps = data.get("apps")
        if isinstance(apps, dict):
            data["apps"] = _decode_json_leaves(apps)
        return data


def _decode_json_leaves(value: Any) -> Any:  # noqa: ANN401 - arbitrary nested config
    if isinstance(value, dict):
        return {key: _decode_json_leaves(item) for key, item in value.items()}
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def resolve_config_path(explicit: Path | None) -> Path | None:
    """The TOML file to load, or None to run on defaults and environment only."""
    if explicit is not None:
        return explicit
    from_env = os.environ.get(CONFIG_ENV)
    if from_env:
        return Path(from_env)
    return DEFAULT_CONFIG_FILE if DEFAULT_CONFIG_FILE.is_file() else None


def load_settings(config_path: Path | None = None) -> Settings:
    """Load and validate settings; raises ``ConfigError`` with a readable message."""
    path = resolve_config_path(config_path)
    data: dict[str, Any] = {}
    if path is not None:
        try:
            with path.open("rb") as fh:
                data = tomllib.load(fh)
        except FileNotFoundError as exc:
            raise ConfigError(f"config file not found: {path}") from exc
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"cannot read config file {path}: {exc}") from exc
    try:
        return Settings(**data)
    except ValidationError as exc:
        source = f"{path} or {ENV_PREFIX}* environment" if path else f"{ENV_PREFIX}* environment"
        raise ConfigError(f"invalid configuration ({source}):\n{format_errors(exc)}") from exc


def format_errors(exc: ValidationError) -> str:
    lines = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "(root)"
        lines.append(f"  {location}: {error['msg']}")
    return "\n".join(lines)
