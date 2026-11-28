"""App manifests: static, validated metadata every app declares."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

APP_ID_PATTERN = r"^[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*$"
SEMVER_PATTERN = r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$"
MIN_FRAME_INTERVAL = 0.02
"""Seconds; caps a session at 50 frames per second."""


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
    version: str = Field(pattern=SEMVER_PATTERN)
    author: str = Field(default="", max_length=100)
    display_modes: tuple[DisplayMode, ...] = Field(default=(DisplayMode.MATRIX,), min_length=1)
    min_width: int = Field(default=8, ge=1, le=512)
    min_height: int = Field(default=8, ge=1, le=512)
    required_providers: tuple[str, ...] = ()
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

    @field_validator("display_modes")
    @classmethod
    def _unique_modes(cls, modes: tuple[DisplayMode, ...]) -> tuple[DisplayMode, ...]:
        if len(set(modes)) != len(modes):
            raise ValueError("display_modes must not repeat")
        return modes
