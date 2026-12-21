"""What a display is: the capabilities document of docs/display-protocol.md §2.

Network devices send it in ``POST register``; local and virtual displays have
built-in documents (``pixelhub.devices.profiles``). The model matches
``protocol/v1/schemas/capabilities.json`` exactly; ``parse_capabilities``
applies the protocol's rules for unknown enum values first.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Technology = Literal["led_matrix", "eink", "lcd", "oled", "amoled", "browser"]
ColourClass = Literal["rgb", "gray", "mono"]
PixelFormat = Literal["RGB888", "RGB565", "GRAY8", "GRAY4", "GRAY2", "MONO1"]
Compression = Literal["none", "rle", "deflate"]
Orientation = Literal[0, 90, 180, 270]
Button = Literal[
    "menu", "back", "up", "down", "left", "right", "confirm", "user1", "user2", "user3", "user4"
]
Gesture = Literal["tap", "long_press", "swipe"]
TransportMode = Literal["pull", "push"]

TECHNOLOGIES: tuple[Technology, ...] = get_args(Technology)
PIXEL_FORMATS: tuple[PixelFormat, ...] = get_args(PixelFormat)
COMPRESSIONS: tuple[Compression, ...] = get_args(Compression)
MAX_NATIVE_SIZE = 4096
U32_MAX = 4294967295

Token = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")]
SemVer = Annotated[
    str,
    StringConstraints(
        min_length=1,
        max_length=32,
        pattern=r"^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$",
    ),
]
U32 = Annotated[int, Field(ge=0, le=U32_MAX)]


class _Model(BaseModel):
    """Receivers ignore unknown members (§1.4) and JSON types are never coerced
    ("5" is not an integer, true is not 1); arrays may arrive as lists."""

    model_config = ConfigDict(extra="ignore", frozen=True, strict=True)


def _unique(values: tuple[Any, ...]) -> tuple[Any, ...]:
    if len(set(values)) != len(values):
        raise ValueError("items must be unique")
    return values


class TouchCapabilities(_Model):
    max_points: int = Field(ge=1, le=10)
    gestures: tuple[Gesture, ...] = Field(max_length=3, strict=False)

    _gestures_unique = field_validator("gestures")(_unique)


class FreeMemory(_Model):
    heap_bytes: U32
    psram_bytes: U32
    largest_block_bytes: U32


class TransportCapabilities(_Model):
    protocol_versions: tuple[Annotated[int, Field(ge=1, le=255)], ...] = Field(
        min_length=1, max_length=8, strict=False
    )
    modes: tuple[TransportMode, ...] = Field(min_length=1, max_length=2, strict=False)
    max_message_bytes: int = Field(ge=1024, le=1048576)
    deflate_window_bits: int = Field(ge=9, le=15)
    range_requests: bool

    _unique_lists = field_validator("protocol_versions", "modes")(_unique)


class DisplayCapabilities(_Model):
    """A display's capabilities. Every field is required; absent features are null, false or []."""

    id: Token
    model: Token
    firmware_version: SemVer
    technology: Technology
    native_width: int = Field(ge=1, le=MAX_NATIVE_SIZE)
    native_height: int = Field(ge=1, le=MAX_NATIVE_SIZE)
    orientations: tuple[Orientation, ...] = Field(min_length=1, max_length=4, strict=False)
    colour: ColourClass
    pixel_formats: tuple[PixelFormat, ...] = Field(min_length=1, max_length=16, strict=False)
    max_frame_rate: float = Field(ge=0, le=120)
    min_refresh_interval_s: float = Field(ge=0, le=86400)
    touch: TouchCapabilities | None
    buttons: tuple[Button, ...] = Field(max_length=11, strict=False)
    brightness_control: bool
    partial_refresh: bool
    battery: bool
    deep_sleep: bool
    compression: tuple[Compression, ...] = Field(min_length=1, max_length=8, strict=False)
    free_memory: FreeMemory
    transport: TransportCapabilities

    _unique_lists = field_validator("orientations", "pixel_formats", "buttons", "compression")(
        _unique
    )

    @field_validator("compression")
    @classmethod
    def _none_listed(cls, value: tuple[Compression, ...]) -> tuple[Compression, ...]:
        if "none" not in value:
            raise ValueError("compression must list 'none'")
        return value

    @property
    def native_size(self) -> tuple[int, int]:
        return self.native_width, self.native_height

    def logical_size(self, orientation: int) -> tuple[int, int]:
        """The upright size apps render at for a panel mounted ``orientation`` degrees."""
        if orientation in (90, 270):
            return self.native_height, self.native_width
        return self.native_width, self.native_height


_ENUM_ARRAYS: dict[tuple[str, ...], tuple[object, ...]] = {
    ("orientations",): get_args(Orientation),
    ("pixel_formats",): PIXEL_FORMATS,
    ("buttons",): get_args(Button),
    ("compression",): COMPRESSIONS,
    ("touch", "gestures"): get_args(Gesture),
    ("transport", "modes"): get_args(TransportMode),
}


def drop_unknown_enum_values(raw: object) -> object:
    """§2: unknown values inside enum arrays are dropped before validation.

    Returns a shallow copy of ``raw`` with those arrays filtered; anything that is
    not shaped as expected is left alone for validation to reject.
    """
    if not isinstance(raw, dict):
        return raw
    document: dict[str, Any] = dict(raw)
    for path, allowed in _ENUM_ARRAYS.items():
        parent: dict[str, Any] = document
        for key in path[:-1]:
            child = parent.get(key)
            if not isinstance(child, dict):
                break
            parent[key] = child = dict(child)
            parent = child
        else:
            values = parent.get(path[-1])
            if isinstance(values, list):
                # bool is an int subclass: True must not pass as orientation 1.
                parent[path[-1]] = [v for v in values if not isinstance(v, bool) and v in allowed]
    return document


def parse_capabilities(raw: object) -> DisplayCapabilities:
    """Validate a decoded capabilities document (raises ``ValidationError``)."""
    return DisplayCapabilities.model_validate(drop_unknown_enum_values(raw))
