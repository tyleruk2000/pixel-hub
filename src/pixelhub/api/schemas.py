"""Request and response models of the HTTP API (see docs/api.md)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from pixelhub.auth import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH
from pixelhub.providers import ProviderStatus
from pixelhub.scheduler import AutomationSettings, Mode, Outcome
from pixelhub.scheduler.solar import Polar
from pixelhub.sdk import AppManifest, HealthStatus
from pixelhub.sdk.events import AppEvent, PriorityName
from pixelhub.sdk.manifest import APP_ID_PATTERN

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


class ActionOut(BaseModel):
    id: str
    label: str
    icon: str | None
    input: str | None
    available: bool
    """Offered now (the app's ``when`` state is true)."""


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
    actions: list[ActionOut] = []
    """The app's controls (``manifest.actions``) and which are offered now."""


class AppStateOut(BaseModel):
    app: str
    running: bool
    state: dict[str, Any]


class ActionResultOut(BaseModel):
    app: str
    action: str
    running: bool
    state: dict[str, Any]
    actions: list[ActionOut]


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


class ReasonOut(BaseModel):
    """Why the active app is showing, e.g. "Schedule: Morning" or "Event: Aircraft overhead"."""

    label: str
    until: datetime | None
    """When this reason ends by itself, if known."""
    returns_to: str | None
    """For interruptions and diagnostics: the app the display goes back to."""


class InterruptionOut(BaseModel):
    source: str
    kind: str
    title: str
    detail: str | None
    priority: int
    priority_name: PriorityName
    trigger: str
    trigger_name: str
    app: str
    """What the display shows for it (``alert`` is the takeover screen)."""
    arrived: datetime
    until: datetime
    starts_at: datetime | None = None
    """While announced: when the display switches to it (Stay cancels, Go now starts it)."""


class PinOut(BaseModel):
    app: str
    until: datetime | None


class SchedulerOut(BaseModel):
    active: str
    mode: Mode | Literal["setup"]
    reason: ReasonOut
    since: datetime
    next_change_at: datetime | None
    next_app: str | None
    """What is expected at ``next_change_at``, if known."""
    override: OverrideOut | None
    interruption: InterruptionOut | None
    queued: list[InterruptionOut]
    pending: InterruptionOut | None = None
    """A takeover announced on the current screen (``POST /api/events/pending/stay|go``)."""
    playlist: str | None
    playlist_index: int | None
    rule: str | None
    pin: PinOut | None
    night: bool
    brightness: int
    """What the display runs at now (schedule and night mode applied)."""


class SunOut(BaseModel):
    date: str
    """The local date, ISO."""
    sunrise: datetime | None
    sunset: datetime | None
    polar: Polar | None


class AutomationOut(BaseModel):
    settings: AutomationSettings
    status: SchedulerOut
    timezone: str
    """The zone schedules follow (the configured one, else the host's)."""
    sun: SunOut | None
    """Today's sunrise and sunset; null until a location is set."""


class EventIn(AppEvent):
    """``POST /api/events``: an event from an integration, or a test."""

    source: str = Field(default="api", pattern=APP_ID_PATTERN, max_length=40)


class EventOut(BaseModel):
    outcome: Outcome
    """shown, queued, extended (a repeat), debounced, cooldown, quiet (night mode),
    unmatched (no trigger) or dropped (queue full or no longer relevant)."""
    trigger: str | None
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
