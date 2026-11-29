"""Built-in capability profiles: the local panel, the browser matrix and virtual displays.

A profile id names a technology and a native size, optionally mounted portrait:
``eink-792x272``, ``lcd-800x480-portrait``. The listed profiles describe the
reference hardware; any other size parses too (``lcd-1024x600``), so the
emulator and virtual devices can try arbitrary resolutions.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Literal

from pixelhub import __version__
from pixelhub.devices.capabilities import DisplayCapabilities, Orientation, Technology
from pixelhub.sdk.profiles import RenderProfile

ProfileKind = Literal["led", "eink", "lcd", "oled", "amoled"]

MATRIX_PROFILE_MAX = (256, 128)
"""Displays up to this size (either way round) render the pixel-exact matrix layout."""
PROFILE_ID = re.compile(
    r"^(led|eink|lcd|oled|amoled)-([1-9][0-9]{0,3})x([1-9][0-9]{0,3})(-portrait)?$"
)
MIN_PROFILE_SIZE = 8

_TECHNOLOGY: dict[ProfileKind, Technology] = {
    "led": "led_matrix",
    "eink": "eink",
    "lcd": "lcd",
    "oled": "oled",
    "amoled": "amoled",
}


class UnknownProfileError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class CapabilityProfile:
    id: str
    label: str
    description: str
    capabilities: DisplayCapabilities
    orientation: Orientation
    """How the display is mounted by default (90 for the portrait variants)."""


def _document(kind: ProfileKind, width: int, height: int, model: str) -> dict[str, Any]:
    """The capabilities of a typical display of ``kind`` (what the reference boards report)."""
    base: dict[str, Any] = {
        "id": f"virtual-{kind}-{width}x{height}",
        "model": model,
        "firmware_version": __version__,
        "technology": _TECHNOLOGY[kind],
        "native_width": width,
        "native_height": height,
        "orientations": [0, 90, 180, 270],
        "touch": None,
        "buttons": [],
        "brightness_control": True,
        "partial_refresh": True,
        "battery": False,
        "deep_sleep": False,
        "compression": ["none", "rle", "deflate"],
        "free_memory": {"heap_bytes": 0, "psram_bytes": 0, "largest_block_bytes": 0},
        "transport": {
            "protocol_versions": [1],
            "modes": ["push", "pull"],
            "max_message_bytes": 15360,
            "deflate_window_bits": 15,
            "range_requests": True,
        },
    }
    touch = {"max_points": 1, "gestures": ["tap", "long_press", "swipe"]}
    specific: dict[ProfileKind, dict[str, Any]] = {
        "led": {
            "colour": "rgb",
            "pixel_formats": ["RGB565", "RGB888"],
            "max_frame_rate": 30,
            "min_refresh_interval_s": 0,
        },
        "eink": {
            "colour": "mono",
            "pixel_formats": ["MONO1"],
            "max_frame_rate": 0.5,
            "min_refresh_interval_s": 5,
            "buttons": ["menu", "back", "up", "down", "confirm"],
            "brightness_control": False,
            "battery": False,  # §2: reports battery fields; the CrowPanel cannot measure it
            "deep_sleep": True,
            "transport": {**base["transport"], "modes": ["pull"]},
        },
        "lcd": {
            "colour": "rgb",
            "pixel_formats": ["RGB565"],
            "max_frame_rate": 10,
            "min_refresh_interval_s": 0,
            "touch": touch,
        },
        "oled": {
            "colour": "mono",
            "pixel_formats": ["MONO1"],
            "max_frame_rate": 30,
            "min_refresh_interval_s": 0,
            "buttons": ["up", "down", "confirm"],
        },
        "amoled": {
            "colour": "rgb",
            "pixel_formats": ["RGB565"],
            "max_frame_rate": 30,
            "min_refresh_interval_s": 0,
            "touch": touch,
            "battery": True,
        },
    }
    return {**base, **specific[kind]}


def capabilities_for(kind: ProfileKind, width: int, height: int, model: str) -> DisplayCapabilities:
    return DisplayCapabilities.model_validate_json(
        json.dumps(_document(kind, width, height, model))
    )


_BUILTIN: tuple[tuple[str, str, str, str], ...] = (
    ("led-128x64", "LED matrix 128x64", "Two 64x64 HUB75 panels side by side", "virtual-hub75"),
    ("led-64x32", "LED matrix 64x32", "One small HUB75 panel", "virtual-hub75"),
    (
        "eink-792x272",
        "E-paper 5.79″ 792x272",
        "Monochrome e-paper, pull mode (Elecrow CrowPanel 5.79″ class)",
        "virtual-epaper",
    ),
    (
        "eink-792x272-portrait",
        "E-paper 5.79″ portrait",
        "The same panel mounted upright (272x792)",
        "virtual-epaper",
    ),
    (
        "lcd-800x480",
        "LCD 5″ 800x480",
        "RGB565 colour with touch, push mode (Elecrow CrowPanel 5″ class)",
        "virtual-lcd",
    ),
    ("lcd-800x480-portrait", "LCD 5″ portrait", "The same LCD mounted upright", "virtual-lcd"),
    ("amoled-240x536", "AMOLED 1.9″ 240x536", "Small colour AMOLED with touch", "virtual-amoled"),
    ("oled-128x64", "OLED 0.96″ 128x64", "Monochrome OLED with three buttons", "virtual-oled"),
)


def parse_profile(profile_id: str) -> CapabilityProfile:
    """A listed profile, or one built for any ``<kind>-<W>x<H>[-portrait]`` id."""
    for known in BUILTIN_PROFILES:
        if known.id == profile_id:
            return known
    match = PROFILE_ID.fullmatch(profile_id)
    if match is None:
        raise UnknownProfileError(
            f"unknown display profile {profile_id!r}; "
            "use e.g. eink-792x272 or lcd-1024x600-portrait"
        )
    kind: ProfileKind = match[1]  # type: ignore[assignment] # the pattern allows only ProfileKind
    width, height = int(match[2]), int(match[3])
    if min(width, height) < MIN_PROFILE_SIZE:
        raise UnknownProfileError(f"a display must be at least {MIN_PROFILE_SIZE} pixels each way")
    portrait = match[4] is not None
    caps = capabilities_for(kind, width, height, f"virtual-{kind}")
    label = f"{kind.upper()} {width}x{height}{' portrait' if portrait else ''}"
    return CapabilityProfile(profile_id, label, "Custom size", caps, 90 if portrait else 0)


def _builtin() -> tuple[CapabilityProfile, ...]:
    profiles = []
    for profile_id, label, description, model in _BUILTIN:
        match = PROFILE_ID.fullmatch(profile_id)
        assert match is not None  # noqa: S101 - built-in ids follow the grammar
        kind: ProfileKind = match[1]  # type: ignore[assignment]
        caps = capabilities_for(kind, int(match[2]), int(match[3]), model)
        profiles.append(
            CapabilityProfile(profile_id, label, description, caps, 90 if match[4] else 0)
        )
    return tuple(profiles)


BUILTIN_PROFILES: tuple[CapabilityProfile, ...] = _builtin()


def browser_matrix(width: int, height: int) -> DisplayCapabilities:
    """The main display as browsers see it over ``/ws/display`` (RGB888 at its panel size)."""
    doc = _document("led", width, height, "browser-matrix")
    doc.update(
        id="main",
        technology="browser",
        pixel_formats=["RGB888"],
        compression=["none"],
        orientations=[0, 90, 180, 270],
    )
    return DisplayCapabilities.model_validate_json(json.dumps(doc))


def local_panel(width: int, height: int) -> DisplayCapabilities:
    """The HUB75 panel wired to this machine (rpi-rgb-led-matrix takes RGB888)."""
    doc = _document("led", width, height, "hub75-local")
    doc.update(id="main", pixel_formats=["RGB888"], compression=["none"])
    return DisplayCapabilities.model_validate_json(json.dumps(doc))


def render_profile_for(caps: DisplayCapabilities) -> RenderProfile:
    """The render profile a display gets: matrix for LED and small screens, eink for e-paper,
    colour for larger LCD/OLED/AMOLED screens."""
    if caps.technology in ("led_matrix", "browser"):
        return RenderProfile.MATRIX
    if caps.technology == "eink":
        return RenderProfile.EINK
    small_w, small_h = MATRIX_PROFILE_MAX
    long_side, short_side = max(caps.native_size), min(caps.native_size)
    if long_side <= small_w and short_side <= small_h:
        return RenderProfile.MATRIX
    return RenderProfile.COLOUR
