"""Pixel-art weather icons drawn for PixelHub: 16x16 for hero screens, 8x8 for tables.

Each WMO weather code maps to one of ten families (``icon_for``); clear and
partly cloudy have day and night variants.
"""

from __future__ import annotations

from enum import StrEnum

from pixelhub.sdk import RGB, PixelArt

PALETTE: dict[str, RGB] = {
    "y": (255, 214, 40),  # sun core
    "o": (255, 150, 0),  # sun rim and rays
    "m": (225, 225, 170),  # moon
    "s": (130, 130, 105),  # moon shade
    "*": (150, 150, 190),  # star
    "w": (215, 218, 228),  # cloud
    "g": (140, 142, 156),  # cloud shade
    "d": (95, 97, 112),  # dark cloud
    "k": (62, 64, 76),  # dark cloud shade
    "b": (70, 150, 255),  # rain
    "c": (150, 200, 255),  # drizzle
    "x": (235, 242, 255),  # snow
    "l": (255, 236, 60),  # lightning
    "f": (150, 152, 162),  # fog
    "h": (95, 97, 106),  # fog, far
}


class Icon(StrEnum):
    CLEAR_DAY = "clear-day"
    CLEAR_NIGHT = "clear-night"
    PARTLY_DAY = "partly-day"
    PARTLY_NIGHT = "partly-night"
    CLOUD = "cloud"
    FOG = "fog"
    DRIZZLE = "drizzle"
    RAIN = "rain"
    SNOW = "snow"
    THUNDER = "thunder"


_LARGE: dict[Icon, tuple[str, ...]] = {
    Icon.CLEAR_DAY: (
        "................",
        ".......o........",
        "..o....o....o...",
        "...o.......o....",
        "......ooo.......",
        ".....oyyyo......",
        "....oyyyyyo.....",
        ".oo.oyyyyyo.oo..",
        "....oyyyyyo.....",
        ".....oyyyo......",
        "......ooo.......",
        "...o.......o....",
        "..o....o....o...",
        ".......o........",
        "................",
        "................",
    ),
    Icon.CLEAR_NIGHT: (
        "................",
        "...........*....",
        ".....mmmm.......",
        "....mmmm......*.",
        "...mmmm.........",
        "..mmmm..........",
        "..mmmm.....*....",
        "..mmmm..........",
        "..mmmms.........",
        "..mmmmms......m.",
        "...mmmmmss..mm..",
        "...smmmmmmmmmm..",
        ".....smmmmmms...",
        ".......ssss.....",
        "................",
        "................",
    ),
    Icon.PARTLY_DAY: (
        "....o...........",
        "....o...o.......",
        ".o..........o...",
        "..ooo.ooo..o....",
        "...oyyyyyo......",
        "..oyyyyyyyo.....",
        "..oyyywwww......",
        "oooyywwwwww.....",
        "..oywwwwwwwww...",
        "..owwwwwwwwwww..",
        "...wwwwwwwwwwww.",
        "..wwwwwwwwwwwww.",
        "..wwwwwwwwwwwww.",
        "...ggggggggggg..",
        "................",
        "................",
    ),
    Icon.PARTLY_NIGHT: (
        "..........*.....",
        "...mmmm.........",
        "..mmmm.......*..",
        ".mmmm...........",
        ".mmm............",
        ".mmm..wwww......",
        ".mmmmwwwwww.....",
        "..mmwwwwwwww....",
        "...wwwwwwwwwww..",
        "..wwwwwwwwwwwww.",
        "..wwwwwwwwwwwww.",
        "..wwwwwwwwwwwww.",
        "...ggggggggggg..",
        "................",
        "................",
        "................",
    ),
    Icon.CLOUD: (
        "................",
        "................",
        ".........ggg....",
        "........ggggg...",
        "....www.gggggg..",
        "...wwwwwgggggg..",
        "..wwwwwwwgggggg.",
        ".wwwwwwwwwggggg.",
        ".wwwwwwwwwwgggg.",
        "wwwwwwwwwwwwwg..",
        "wwwwwwwwwwwwww..",
        "wwwwwwwwwwwwww..",
        ".gggggggggggg...",
        "................",
        "................",
        "................",
    ),
    Icon.FOG: (
        "................",
        "................",
        "................",
        "..hhhhhhhhhh....",
        "................",
        "....ffffffffff..",
        "................",
        ".ffffffffffff...",
        "................",
        "...hhhhhhhhhhhh.",
        "................",
        ".fffffffffff....",
        "................",
        "....hhhhhhhh....",
        "................",
        "................",
    ),
    Icon.DRIZZLE: (
        "................",
        "......www.......",
        ".....wwwww......",
        "...ww.wwwwww....",
        "..wwwwwwwwwww...",
        ".wwwwwwwwwwwww..",
        ".wwwwwwwwwwwwww.",
        ".wwwwwwwwwwwwww.",
        "..gggggggggggg..",
        "................",
        "...c....c....c..",
        "................",
        ".....c....c.....",
        "................",
        "...c....c....c..",
        "................",
    ),
    Icon.RAIN: (
        "................",
        "......ggg.......",
        ".....ggggg......",
        "...gg.gggggg....",
        "..ggggggggggg...",
        ".ggggggggggggg..",
        ".gggggggggggggg.",
        ".gggggggggggggg.",
        "..dddddddddddd..",
        "................",
        "...b...b...b....",
        "..b...b...b...b.",
        ".b...b...b...b..",
        "....b...b...b...",
        "...b...b...b....",
        "................",
    ),
    Icon.SNOW: (
        "................",
        "......www.......",
        ".....wwwww......",
        "...ww.wwwwww....",
        "..wwwwwwwwwww...",
        ".wwwwwwwwwwwww..",
        ".wwwwwwwwwwwwww.",
        ".wwwwwwwwwwwwww.",
        "..gggggggggggg..",
        "................",
        "..x.x.....x.x...",
        "...x...x...x....",
        "..x.x.x.x.x.x...",
        ".......x........",
        ".....x.....x....",
        "................",
    ),
    Icon.THUNDER: (
        "................",
        "......ddd.......",
        ".....ddddd......",
        "...dd.dddddd....",
        "..ddddddddddd...",
        ".dddddddddddddd.",
        ".dddddddddddddd.",
        ".dddddddddddddd.",
        "..kkkkllkkkkkk..",
        "......ll........",
        ".....ll.........",
        "....llllll......",
        "......ll........",
        ".....ll.........",
        ".....l..........",
        "................",
    ),
}

_SMALL: dict[Icon, tuple[str, ...]] = {
    Icon.CLEAR_DAY: (
        "o..o..o.",
        ".oyyyo..",
        ".yyyyy..",
        "oyyyyyo.",
        ".yyyyy..",
        ".oyyyo..",
        "o..o..o.",
        "........",
    ),
    Icon.CLEAR_NIGHT: (
        "..mmm...",
        ".mm.....",
        "mmm.....",
        "mmm.....",
        "mmm...m.",
        ".mmmmmm.",
        "..mmmm..",
        "........",
    ),
    Icon.PARTLY_DAY: (
        "o.o.....",
        ".yyy....",
        "oyyww...",
        ".ywwwww.",
        "wwwwwwww",
        "wwwwwwww",
        ".gggggg.",
        "........",
    ),
    Icon.PARTLY_NIGHT: (
        ".mmm....",
        "mm......",
        "mm.ww...",
        "mwwwwww.",
        "wwwwwwww",
        "wwwwwwww",
        ".gggggg.",
        "........",
    ),
    Icon.CLOUD: (
        "........",
        "....ggg.",
        ".ww.gggg",
        "wwwwwggg",
        "wwwwwwwg",
        "wwwwwww.",
        ".gggggg.",
        "........",
    ),
    Icon.FOG: (
        "........",
        "hhhhhh..",
        "........",
        "..ffffff",
        "........",
        "ffffff..",
        "........",
        "..hhhhhh",
    ),
    Icon.DRIZZLE: (
        "..www...",
        ".wwwwww.",
        "wwwwwwww",
        ".gggggg.",
        "........",
        ".c..c..c",
        "........",
        "c..c..c.",
    ),
    Icon.RAIN: (
        "..ggg...",
        ".gggggg.",
        "gggggggg",
        ".dddddd.",
        "..b..b..",
        ".b..b..b",
        "b..b..b.",
        "........",
    ),
    Icon.SNOW: (
        "..www...",
        ".wwwwww.",
        "wwwwwwww",
        ".gggggg.",
        "........",
        "x..x..x.",
        ".x..x..x",
        "x..x..x.",
    ),
    Icon.THUNDER: (
        "..ddd...",
        ".dddddd.",
        "dddddddd",
        ".kklkkk.",
        "...ll...",
        "..llll..",
        "...ll...",
        "..l.....",
    ),
}

LARGE: dict[Icon, PixelArt] = {icon: PixelArt(rows, PALETTE) for icon, rows in _LARGE.items()}
SMALL: dict[Icon, PixelArt] = {icon: PixelArt(rows, PALETTE) for icon, rows in _SMALL.items()}

_FAMILIES: tuple[tuple[frozenset[int], Icon], ...] = (
    (frozenset({0, 1}), Icon.CLEAR_DAY),
    (frozenset({2}), Icon.PARTLY_DAY),
    (frozenset({3}), Icon.CLOUD),
    (frozenset({45, 48}), Icon.FOG),
    (frozenset({51, 53, 55, 56, 57}), Icon.DRIZZLE),
    (frozenset({61, 63, 65, 66, 67, 80, 81, 82}), Icon.RAIN),
    (frozenset({71, 73, 75, 77, 85, 86}), Icon.SNOW),
    (frozenset({95, 96, 99}), Icon.THUNDER),
)


def icon_for(code: int | None, *, is_day: bool = True) -> Icon | None:
    """The icon family for a WMO weather code; None for a missing or unknown code."""
    if code is None:
        return None
    for codes, icon in _FAMILIES:
        if code in codes:
            if not is_day and icon is Icon.CLEAR_DAY:
                return Icon.CLEAR_NIGHT
            if not is_day and icon is Icon.PARTLY_DAY:
                return Icon.PARTLY_NIGHT
            return icon
    return None


_TEXT: dict[int, tuple[str, str]] = {
    # code: (long, short) - short fits 64 px in the 4x6 font
    0: ("CLEAR", "CLEAR"),
    1: ("MAINLY CLEAR", "CLEAR"),
    2: ("PARTLY CLOUDY", "PTLY CLDY"),
    3: ("OVERCAST", "OVERCAST"),
    45: ("FOG", "FOG"),
    48: ("RIME FOG", "RIME FOG"),
    51: ("LIGHT DRIZZLE", "DRIZZLE"),
    53: ("DRIZZLE", "DRIZZLE"),
    55: ("HEAVY DRIZZLE", "DRIZZLE"),
    56: ("FREEZING DRIZZLE", "FRZ DRZL"),
    57: ("FREEZING DRIZZLE", "FRZ DRZL"),
    61: ("LIGHT RAIN", "LT RAIN"),
    63: ("RAIN", "RAIN"),
    65: ("HEAVY RAIN", "HVY RAIN"),
    66: ("FREEZING RAIN", "FRZ RAIN"),
    67: ("FREEZING RAIN", "FRZ RAIN"),
    71: ("LIGHT SNOW", "LT SNOW"),
    73: ("SNOW", "SNOW"),
    75: ("HEAVY SNOW", "HVY SNOW"),
    77: ("SNOW GRAINS", "SNOW GRN"),
    80: ("RAIN SHOWERS", "SHOWERS"),
    81: ("RAIN SHOWERS", "SHOWERS"),
    82: ("HEAVY SHOWERS", "HVY SHWR"),
    85: ("SNOW SHOWERS", "SNOW SHW"),
    86: ("SNOW SHOWERS", "SNOW SHW"),
    95: ("THUNDERSTORM", "THUNDER"),
    96: ("THUNDER, HAIL", "T-STORM"),
    99: ("THUNDER, HAIL", "T-STORM"),
}


def condition_text(code: int | None, *, short: bool = False) -> str | None:
    """Upper-case description of a WMO code (Open-Meteo's table); None if unknown."""
    if code is None or code not in _TEXT:
        return None
    long, brief = _TEXT[code]
    return brief if short else long
