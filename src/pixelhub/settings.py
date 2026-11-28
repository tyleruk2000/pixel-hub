"""Typed settings that live in the store and are edited in the web UI.

Every model validates on load as well as on save, so a hand-edited or
outdated database falls back to defaults for the affected key instead of
stopping the service (see ``Hub``).
"""

from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pixelhub.sdk.manifest import APP_ID_PATTERN
from pixelhub.sdk.types import TimeZoneName

MIN_DISPLAY_SIZE = 8
MAX_DISPLAY_SIZE = 512
MIN_DWELL_SECONDS = 5
MAX_DWELL_SECONDS = 24 * 3600
MAX_PLAYLIST_ITEMS = 50
IDLE_APP = "clock"
"""Shown when no enabled app can be shown, so the display is never blank."""

Rotation = Literal[0, 90, 180, 270]
Units = Literal["metric", "imperial"]
HourFormat = Literal[12, 24]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DisplaySettings(_Model):
    width: int = Field(
        default=128,
        ge=MIN_DISPLAY_SIZE,
        le=MAX_DISPLAY_SIZE,
        description="Panel width in pixels as wired, before rotation",
    )
    height: int = Field(default=64, ge=MIN_DISPLAY_SIZE, le=MAX_DISPLAY_SIZE)
    brightness: int = Field(default=100, ge=0, le=100, description="Percent; applied by adapters")
    rotation: Rotation = Field(
        default=0,
        description="Clockwise degrees the panel is mounted at. Apps render upright at the "
        "logical size (width and height swap for 90 and 270).",
    )

    @property
    def logical_size(self) -> tuple[int, int]:
        """The size apps render at: the panel size, turned upright."""
        if self.rotation in (90, 270):
            return self.height, self.width
        return self.width, self.height


class Location(_Model):
    name: str = Field(default="", max_length=80, description="Shown by apps, e.g. 'London'")
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def _both_or_neither(self) -> Self:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("give both latitude and longitude, or neither")
        return self


class GeneralSettings(_Model):
    location: Location = Field(default_factory=Location)
    timezone: TimeZoneName | None = Field(
        default=None, description="IANA time zone; null uses the host's local zone"
    )
    units: Units = "metric"
    hour_format: HourFormat = 24


class PlaylistItem(_Model):
    app: str = Field(pattern=APP_ID_PATTERN, max_length=40)
    duration_s: int | None = Field(
        default=None,
        ge=MIN_DWELL_SECONDS,
        le=MAX_DWELL_SECONDS,
        description="Seconds on screen; null uses the default dwell",
    )


class RotationSettings(_Model):
    enabled: bool = False
    default_dwell_s: int = Field(default=30, ge=MIN_DWELL_SECONDS, le=MAX_DWELL_SECONDS)
    items: tuple[PlaylistItem, ...] = Field(default=(), max_length=MAX_PLAYLIST_ITEMS)


class SelectedApp(_Model):
    """The app shown when rotation is off (the manual selection)."""

    app: str = Field(default=IDLE_APP, pattern=APP_ID_PATTERN, max_length=40)
