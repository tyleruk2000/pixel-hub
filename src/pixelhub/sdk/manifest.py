"""App manifests: static, validated metadata every app declares."""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from pixelhub.devices.capabilities import Technology
from pixelhub.sdk.actions import MAX_ACTIONS, AppAction
from pixelhub.sdk.profiles import RenderProfile

APP_ID_PATTERN = r"^[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*$"
SEMVER_PATTERN = r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$"
MIN_FRAME_INTERVAL = 0.02
"""Seconds; caps a session at 50 frames per second."""
PROVIDER_ID_PATTERN = APP_ID_PATTERN
ICON_ART_SIZE = 7
"""``icon_art`` is 7 rows of 7 characters: ``#`` lit, ``.`` dark."""


class AppCategory(StrEnum):
    """Catalogue grouping in the web UI."""

    UTILITIES = "utilities"
    """Clock and utilities."""
    WEATHER = "weather"
    AVIATION = "aviation"
    RADIO_SPACE = "radio-space"
    """Radio and space."""
    TRANSPORT = "transport"
    SPORT = "sport"
    DIAGNOSTICS = "diagnostics"
    OTHER = "other"


class DisplayMode(StrEnum):
    MATRIX = "matrix"
    """Renders pixels with ``render(canvas, ctx)``."""
    DASHBOARD = "dashboard"
    """Exposes ``state()`` for the native web dashboard."""


class AppManifest(BaseModel):
    """Metadata describing an app. Declared once per plugin class."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(
        min_length=2,
        max_length=40,
        pattern=APP_ID_PATTERN,
        description="Stable slug: lowercase letters/digits, single '-' or '_' separators",
    )
    name: str = Field(min_length=1, max_length=60)
    description: str = Field(default="", max_length=500)
    icon: str = Field(
        default="app",
        min_length=1,
        max_length=40,
        pattern=APP_ID_PATTERN,
        description="Icon name for the web UI",
    )
    icon_art: tuple[str, ...] | None = Field(
        default=None,
        description="Optional 7x7 LED pictogram for the web UI: 7 strings of '#' (lit) and '.'",
    )
    category: AppCategory = AppCategory.OTHER
    version: str = Field(pattern=SEMVER_PATTERN)
    author: str = Field(default="", max_length=100)
    display_modes: tuple[DisplayMode, ...] = Field(default=(DisplayMode.MATRIX,), min_length=1)
    profiles: tuple[RenderProfile, ...] = Field(
        default=(RenderProfile.MATRIX,),
        description="Render profiles with a native layout; 'matrix' is required. Other "
        "displays get the matrix layout scaled up (docs/devices.md)",
    )
    suits: tuple[Technology, ...] = Field(
        default=(),
        description="Display technologies the app is recommended for (a hint in the web UI, "
        "never a restriction). Empty: those its native profiles cover",
    )
    min_width: int = Field(default=8, ge=1, le=512)
    min_height: int = Field(default=8, ge=1, le=512)
    required_providers: tuple[str, ...] = Field(
        default=(),
        description="Ids of the data providers the app subscribes to (see docs/providers.md)",
    )
    attribution: str = Field(
        default="",
        max_length=200,
        description="Credit the data source requires, shown with the app in the web UI",
    )
    attribution_url: str | None = Field(default=None, max_length=200, pattern=r"^https?://")
    refresh_interval: float | None = Field(
        default=None,
        gt=0,
        description="Seconds between update() calls; None runs update() once at start",
    )
    frame_interval: float = Field(
        default=1.0,
        ge=MIN_FRAME_INTERVAL,
        le=3600,
        description="Seconds between frame boundaries, aligned to wall-clock time",
    )
    actions: tuple[AppAction, ...] = Field(
        default=(),
        max_length=MAX_ACTIONS,
        description="Named controls (buttons in the web UI, the actions API, display input); "
        "implemented by on_action",
    )

    @field_validator("icon_art")
    @classmethod
    def _icon_art_shape(cls, art: tuple[str, ...] | None) -> tuple[str, ...] | None:
        if art is None:
            return None
        if len(art) != ICON_ART_SIZE or any(
            len(row) != ICON_ART_SIZE or set(row) - {"#", "."} for row in art
        ):
            raise ValueError("icon_art must be 7 strings of 7 characters, each '#' or '.'")
        return art

    @field_validator("required_providers")
    @classmethod
    def _provider_ids(cls, ids: tuple[str, ...]) -> tuple[str, ...]:
        pattern = re.compile(PROVIDER_ID_PATTERN)
        bad = [i for i in ids if not pattern.fullmatch(i) or len(i) > 40]  # noqa: PLR2004
        if bad:
            raise ValueError(f"invalid provider ids: {', '.join(bad)}")
        if len(set(ids)) != len(ids):
            raise ValueError("required_providers must not repeat")
        return ids

    @field_validator("display_modes", "profiles", "suits")
    @classmethod
    def _unique(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(values)) != len(values):
            raise ValueError("values must not repeat")
        return values

    @field_validator("actions")
    @classmethod
    def _action_ids(cls, actions: tuple[AppAction, ...]) -> tuple[AppAction, ...]:
        ids = [a.id for a in actions]
        if len(set(ids)) != len(ids):
            raise ValueError("action ids must not repeat")
        return actions

    def action(self, action_id: str) -> AppAction | None:
        return next((a for a in self.actions if a.id == action_id), None)

    @model_validator(mode="after")
    def _matrix_layout(self) -> AppManifest:
        if RenderProfile.MATRIX not in self.profiles:
            raise ValueError("profiles must include 'matrix': it is the fallback for every display")
        return self
