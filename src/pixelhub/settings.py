"""Typed settings that live in the store and are edited in the web UI.

Every model validates on load as well as on save, so a hand-edited or
outdated database falls back to defaults for the affected key instead of
stopping the service (see ``Hub``).
"""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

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


ProviderMode = Literal["live", "simulated"]
MAX_PROVIDER_OVERRIDES = 100


class DataSettings(_Model):
    """Where apps' data comes from: live services or deterministic simulated sources."""

    simulate: bool = Field(
        default=False, description="Use simulated data for every provider (demos, offline use)"
    )
    providers: dict[
        Annotated[str, StringConstraints(pattern=APP_ID_PATTERN, max_length=40)], ProviderMode
    ] = Field(
        default_factory=dict,
        max_length=MAX_PROVIDER_OVERRIDES,
        description="Per-provider override of 'simulate', by provider id",
    )

    def overrides(self) -> dict[str, bool]:
        return {pid: mode == "simulated" for pid, mode in self.providers.items()}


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


# -- LED panel (HUB75) output --------------------------------------------------------------

HardwareMapping = Literal["adafruit-hat", "adafruit-hat-pwm", "regular"]
PanelType = Literal["", "FM6126A", "FM6127"]
RgbSequence = Literal["RGB", "RBG", "GRB", "GBR", "BRG", "BGR"]

MAX_PARALLEL = {"adafruit-hat": 1, "adafruit-hat-pwm": 1, "regular": 3}
"""Parallel chains each mapping wires up (the driver aborts the process beyond this)."""

PANEL_DRIVER_FIELDS = (
    "hardware_mapping",
    "rows",
    "cols",
    "chain_length",
    "parallel",
    "gpio_slowdown",
    "panel_type",
    "row_address_type",
    "multiplexing",
    "pwm_bits",
    "pwm_lsb_nanoseconds",
    "led_rgb_sequence",
    "disable_hardware_pulsing",
)
"""Options the driver reads only when it initialises: changing one needs a restart."""


class ColourCorrection(_Model):
    """Applied to the LED panel output only, in one lookup-table pass per frame."""

    red: int = Field(default=100, ge=0, le=100, description="Red gain, percent")
    green: int = Field(default=100, ge=0, le=100, description="Green gain, percent")
    blue: int = Field(default=100, ge=0, le=100, description="Blue gain, percent")
    gamma: float = Field(
        default=1.0,
        ge=0.5,
        le=3.0,
        description="Extra gamma on top of the driver's own CIE 1931 luminance correction; "
        "1.0 leaves it unchanged",
    )

    @property
    def identity(self) -> bool:
        return (self.red, self.green, self.blue, self.gamma) == (100, 100, 100, 1.0)


class PanelSettings(_Model):
    """The HUB75 LED panel driver (rpi-rgb-led-matrix). Names follow its ``RGBMatrixOptions``."""

    enabled: bool = Field(default=False, description="Drive a HUB75 panel from this machine")
    hardware_mapping: HardwareMapping = "adafruit-hat"
    rows: int = Field(default=64, ge=8, le=64, multiple_of=2, description="Rows per panel")
    cols: int = Field(default=64, ge=16, le=256, description="Columns per panel")
    chain_length: int = Field(default=2, ge=1, le=16, description="Panels daisy-chained")
    parallel: int = Field(default=1, ge=1, le=3, description="Parallel chains")
    gpio_slowdown: int = Field(default=2, ge=0, le=10)
    panel_type: PanelType = Field(default="", description="Driver chip init sequence, if any")
    row_address_type: int = Field(default=0, ge=0, le=5)
    multiplexing: int = Field(default=0, ge=0, le=30)
    pwm_bits: int = Field(default=11, ge=1, le=11)
    pwm_lsb_nanoseconds: int = Field(default=130, ge=50, le=3000)
    led_rgb_sequence: RgbSequence = "RGB"
    disable_hardware_pulsing: bool = False
    colour: ColourCorrection = Field(default_factory=ColourCorrection)

    @model_validator(mode="after")
    def _wiring(self) -> Self:
        limit = MAX_PARALLEL[self.hardware_mapping]
        if self.parallel > limit:
            raise ValueError(
                f"the {self.hardware_mapping} mapping drives {limit} chain(s); "
                f"parallel {self.parallel} is not possible"
            )
        width, height = self.size
        if width > MAX_DISPLAY_SIZE or height > MAX_DISPLAY_SIZE:
            raise ValueError(
                f"{self.cols}x{self.chain_length} by {self.rows}x{self.parallel} is "
                f"{width}x{height}; at most {MAX_DISPLAY_SIZE} each way is supported"
            )
        return self

    @property
    def size(self) -> tuple[int, int]:
        """The wired size: panels chained side by side, parallel chains stacked."""
        return self.cols * self.chain_length, self.rows * self.parallel

    def driver_options(self) -> dict[str, object]:
        return {name: getattr(self, name) for name in PANEL_DRIVER_FIELDS}

    def describe(self) -> str:
        width, height = self.size
        panels = f"{self.chain_length} x {self.cols}x{self.rows}"
        if self.parallel > 1:
            panels += f" x {self.parallel} parallel"
        return f"{width}x{height} ({panels})"
