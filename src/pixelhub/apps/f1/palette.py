"""Colours with meaning on F1 screens: teams, tyres, track status."""

from __future__ import annotations

from pixelhub.apps.f1.race import TrackStatus
from pixelhub.sdk import RGB
from pixelhub.sdk.screen import ACCENT, ALERT, CAUTION, GOOD, LABEL

TEAM_COLOURS: dict[str, RGB] = {
    "mercedes": (0x00, 0xD7, 0xB6),
    "ferrari": (0xED, 0x11, 0x31),
    "red_bull": (0x47, 0x81, 0xD7),
    "mclaren": (0xF4, 0x76, 0x00),
    "rb": (0x6C, 0x98, 0xFF),
    "alpine": (0x00, 0xA1, 0xE8),
    "haas": (0x9C, 0x9F, 0xA2),
    "audi": (0xF5, 0x05, 0x37),
    "sauber": (0x52, 0xE2, 0x52),
    "williams": (0x18, 0x68, 0xDB),
    "aston_martin": (0x22, 0x99, 0x71),
    "cadillac": (0x90, 0x90, 0x90),
}
"""Jolpica constructor id -> colour, as OpenF1 reports ``team_colour`` (2026 season).
Jolpica has no colours; unknown teams are drawn grey."""

TYRES: dict[str, tuple[str, RGB]] = {
    "SOFT": ("S", (235, 45, 45)),
    "MEDIUM": ("M", (250, 205, 20)),
    "HARD": ("H", (225, 225, 225)),
    "INTERMEDIATE": ("I", (40, 190, 70)),
    "WET": ("W", (40, 120, 235)),
}

STATUS_RULE: dict[TrackStatus, RGB] = {
    TrackStatus.PRE: ACCENT,
    TrackStatus.GREEN: GOOD,
    TrackStatus.YELLOW: CAUTION,
    TrackStatus.VSC: CAUTION,
    TrackStatus.SC: CAUTION,
    TrackStatus.RED: ALERT,
    TrackStatus.FINISHED: (230, 230, 230),
}
STATUS_TEXT: dict[TrackStatus, str] = {
    TrackStatus.PRE: "GRID",
    TrackStatus.GREEN: "GREEN",
    TrackStatus.YELLOW: "YELLOW",
    TrackStatus.VSC: "VSC",
    TrackStatus.SC: "SAFETY CAR",
    TrackStatus.RED: "RED FLAG",
    TrackStatus.FINISHED: "FINISHED",
}


def team_colour(constructor_id: str | None = None, colour: RGB | None = None) -> RGB:
    if colour is not None:
        return colour
    return TEAM_COLOURS.get(constructor_id or "", LABEL)


def dim(color: RGB, factor: float = 0.45) -> RGB:
    return (round(color[0] * factor), round(color[1] * factor), round(color[2] * factor))
