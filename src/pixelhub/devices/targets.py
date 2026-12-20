"""Display targets: the displays PixelHub manages besides (and including) the main display.

``main`` is the scheduler's display (its size and rotation are the display
settings; the HUB75 panel and ``/display/matrix`` browsers show it). Every
other target is a paired network ``device`` or a ``virtual`` display for trying
layouts. It follows main, shows one app, rotates a playlist or runs its own
weekly schedule. The ``targets`` table stores settings. Device tokens are kept
apart and never leave the database (nor enter backups).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from pixelhub.devices.capabilities import (
    Button,
    Compression,
    DisplayCapabilities,
    Orientation,
    PixelFormat,
)
from pixelhub.render.themes import PanelTheme
from pixelhub.scheduler.model import MAX_RULES, ScheduleRule, Target
from pixelhub.sdk.input import InputAction
from pixelhub.sdk.manifest import APP_ID_PATTERN

MAIN_TARGET = "main"
TARGET_ID_PATTERN = r"^(main|dev_[a-z0-9]{8,24}|virt_[a-z0-9]{8,24})$"
MAX_TARGETS = 32
DEFAULT_PULL_INTERVAL_S = 300
MAX_FRAME_RATE_DEFAULT = 10.0

TargetId = Annotated[str, StringConstraints(pattern=TARGET_ID_PATTERN)]
AppId = Annotated[str, StringConstraints(pattern=APP_ID_PATTERN, max_length=40)]
PlaylistId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,40}$")]
TargetKind = Literal["main", "device", "virtual"]
TransportChoice = Literal["auto", "pull", "push"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FollowMain(_Model):
    kind: Literal["main"] = "main"


class ShowApp(_Model):
    kind: Literal["app"] = "app"
    app: AppId


class ShowPlaylist(_Model):
    kind: Literal["playlist"] = "playlist"
    playlist: PlaylistId
    """A playlist from the automation settings; its items and dwell times apply."""


class WeeklySchedule(_Model):
    """This screen's own rules. Only playlist definitions are shared with main."""

    kind: Literal["weekly"] = "weekly"
    default: Target
    rules: tuple[ScheduleRule, ...] = Field(default=(), max_length=MAX_RULES)

    @model_validator(mode="after")
    def _distinct_rules(self) -> Self:
        if len({rule.id for rule in self.rules}) != len(self.rules):
            raise ValueError("each schedule rule needs a distinct id")
        return self


Assignment = Annotated[
    FollowMain | ShowApp | ShowPlaylist | WeeklySchedule, Field(discriminator="kind")
]


InputSource = (
    Button | Literal["tap", "long_press", "swipe_left", "swipe_right", "swipe_up", "swipe_down"]
)
SWIPES: dict[str, InputSource] = {
    "left": "swipe_left",
    "right": "swipe_right",
    "up": "swipe_up",
    "down": "swipe_down",
}
DEFAULT_ACTIONS: dict[InputSource, InputAction] = {
    "tap": "select",
    "long_press": "back",
    "swipe_left": "next",
    "swipe_right": "previous",
    "up": "previous",
    "left": "previous",
    "down": "next",
    "right": "next",
    "confirm": "select",
    "back": "back",
    "menu": "home",
}


class TargetSettings(_Model):
    theme: PanelTheme | None = None
    orientation: Orientation = Field(
        default=0, description="Clockwise degrees the display is mounted at"
    )
    brightness: int | None = Field(
        default=None,
        ge=0,
        le=100,
        description="Percent; null follows the main display (its schedule and night mode)",
    )
    refresh_interval_s: int = Field(
        default=DEFAULT_PULL_INTERVAL_S,
        ge=1,
        le=86400,
        description="Pull devices: longest sleep between wakes (frames that change sooner "
        "still wait for this, or for the app's next change if earlier)",
    )
    max_frame_rate: float | None = Field(
        default=None, gt=0, le=120, description="Push devices: frames per second; null: 10"
    )
    pixel_format: PixelFormat | Literal["auto"] = "auto"
    compression: Compression | Literal["auto"] = "auto"
    transport: TransportChoice = Field(
        default="auto", description="Pull or push; auto uses the device's preference"
    )
    dither: bool = Field(
        default=False,
        description="Monochrome displays: dither matrix art instead of a sharp threshold",
    )
    accept_input: bool = Field(default=True, description="Pass touch and buttons to apps")
    input_bindings: dict[InputSource, InputAction | Literal["ignore"]] = Field(
        default_factory=dict, description="Overrides for upright gestures and button presses"
    )

    def input_action(self, source: InputSource | None) -> InputAction | None:
        """A missing override keeps the protocol default, including unmapped controls."""
        if not self.accept_input or source is None:
            return None
        action = self.input_bindings.get(source, DEFAULT_ACTIONS.get(source))
        return None if action == "ignore" else action


class MainTarget(_Model):
    """The main display's name and group (its other settings are the display settings)."""

    name: str = Field(default="Main display", min_length=1, max_length=64)
    group: str = Field(default="", max_length=40)


class StoredTarget(_Model):
    id: TargetId
    name: str = Field(min_length=1, max_length=64)
    group: str = Field(default="", max_length=40)
    kind: Literal["device", "virtual"]
    profile: str | None = Field(
        default=None, max_length=40, description="Virtual targets: the profile they emulate"
    )
    capabilities: DisplayCapabilities
    settings: TargetSettings = Field(default_factory=TargetSettings)
    assignment: Assignment = Field(default_factory=FollowMain)
    app_configs: dict[AppId, dict[str, Any]] = Field(default_factory=dict)
    """Complete app settings for this display. Absent apps follow their shared settings."""
    config_version: int = Field(default=1, ge=1, le=4294967295)
    """Devices: increases whenever the config document they receive changes (§4)."""
    config_digest: str = Field(default="", max_length=64)
    """Digest of the config document last numbered ``config_version``."""
