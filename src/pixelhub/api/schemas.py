"""Request and response models of the HTTP API (see docs/api.md)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from pixelhub.auth import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH
from pixelhub.providers import ProviderStatus
from pixelhub.scheduler import Mode
from pixelhub.sdk import AppManifest, HealthStatus
from pixelhub.sdk.manifest import APP_ID_PATTERN
from pixelhub.settings import RotationSettings

PROTOCOL_VERSION = 1
SECRET_NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"  # noqa: S105 - a pattern
MAX_SECRET_LENGTH = 4096

Password = Field(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# -- public ------------------------------------------------------------------------------


class PluginProblemOut(BaseModel):
    source: str
    message: str


class HealthBrief(BaseModel):
    """What anonymous callers see."""

    status: Literal["ok", "degraded"]
    version: str


class HealthOut(HealthBrief):
    """What a logged-in caller sees."""

    apps: dict[str, HealthStatus]
    problems: list[PluginProblemOut]
    provider_errors: list[str] = []
    """Data providers whose last fetch failed: ``key: message``."""


class DisplayOut(BaseModel):
    width: int
    """Panel size as wired."""
    height: int
    rotation: int
    brightness: int
    logical_width: int
    """The upright size apps render at and emulators show."""
    logical_height: int
    active_app: str
    protocol: int = PROTOCOL_VERSION


# -- session -----------------------------------------------------------------------------


class SessionOut(BaseModel):
    setup_required: bool
    authenticated: bool


class SetupIn(_In):
    code: str = Field(min_length=1, max_length=32)
    password: str = Password


class LoginIn(_In):
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class PasswordChangeIn(_In):
    current: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)
    new: str = Password


# -- apps --------------------------------------------------------------------------------


class AppOut(BaseModel):
    id: str
    manifest: AppManifest
    source: Literal["builtin", "local"]
    config_schema: dict[str, Any]
    config: dict[str, Any]
    """The effective config, defaults included."""
    enabled: bool
    health: HealthStatus
    running: bool
    active: bool
    """On the main display right now."""
    renderable: bool
    """Fits the display's current (upright) size."""
    providers: list[ProviderStatus] = []
    """Data providers the app used in its current or last run."""


class AppStateOut(BaseModel):
    app: str
    running: bool
    state: dict[str, Any]


class AppConfigIn(_In):
    config: dict[str, Any]


class AppEnabledIn(_In):
    enabled: bool


# -- display and automation --------------------------------------------------------------


class SelectIn(_In):
    app: str = Field(pattern=APP_ID_PATTERN, max_length=40)


class OverrideOut(BaseModel):
    app: str
    until: datetime
    reason: str


class SchedulerOut(BaseModel):
    active: str
    mode: Mode | Literal["setup"]
    since: datetime
    next_change_at: datetime | None
    override: OverrideOut | None
    playlist_index: int | None


class AutomationOut(BaseModel):
    rotation: RotationSettings
    status: SchedulerOut


class TestPatternIn(_In):
    duration_s: int = Field(default=30, ge=5, le=600)


# -- settings ----------------------------------------------------------------------------


class SecretOut(BaseModel):
    name: str
    is_set: Literal[True] = True
    updated_at: datetime


class SecretIn(_In):
    value: str = Field(min_length=1, max_length=MAX_SECRET_LENGTH)


# -- data providers ----------------------------------------------------------------------


class ProviderOut(BaseModel):
    id: str
    mode: Literal["default", "live", "simulated"]
    """The per-provider override; ``default`` follows the global setting."""
    simulated: bool
    """What the provider uses now."""
    apps: list[str]
    """Installed apps that declare this provider."""
    entries: list[ProviderStatus]
    """One per cached key (e.g. per location), subscribed or idle."""


class ProvidersOut(BaseModel):
    simulate: bool
    providers: list[ProviderOut]
