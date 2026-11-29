"""Tiny national flags (12x8) for the season's host countries: PixelHub's own simplified
pixel art of public national flags, keyed by Jolpica's ``country`` names."""

from __future__ import annotations

from pixelhub.sdk import PixelArt

W, H = 12, 8

_PALETTE = {
    "r": (220, 30, 40),
    "w": (235, 235, 235),
    "b": (20, 50, 150),
    "l": (60, 140, 230),
    "g": (20, 150, 70),
    "y": (250, 200, 0),
    "k": (40, 40, 40),
    "m": (140, 20, 60),
    "o": (150, 100, 40),
}

_ART: dict[str, tuple[str, ...]] = {
    "Australia": (
        "bwbrbwbbbbbb",
        "wwwrwwbbbwbb",
        "rrrrrrbbbbbb",
        "bwbrbwbbbbwb",
        "bbbbbbbbwbbb",
        "bbwbbbbbbbbb",
        "bbbbbbbbbwbb",
        "bbbbbbbbbbbb",
    ),
    "UK": (
        "wbbbbrrbbbbw",
        "bwbbbrrbbbwb",
        "wwwwwrrwwwww",
        "rrrrrrrrrrrr",
        "rrrrrrrrrrrr",
        "wwwwwrrwwwww",
        "bwbbbrrbbbwb",
        "wbbbbrrbbbbw",
    ),
    "USA": (
        "bwbwbrrrrrrr",
        "bbbbbwwwwwww",
        "bwbwbrrrrrrr",
        "bbbbbwwwwwww",
        "rrrrrrrrrrrr",
        "wwwwwwwwwwww",
        "rrrrrrrrrrrr",
        "wwwwwwwwwwww",
    ),
    "Japan": (
        "wwwwwwwwwwww",
        "wwwwwrrwwwww",
        "wwwwrrrrwwww",
        "wwwrrrrrrwww",
        "wwwrrrrrrwww",
        "wwwwrrrrwwww",
        "wwwwwrrwwwww",
        "wwwwwwwwwwww",
    ),
    "China": (
        "rrrrrrrrrrrr",
        "ryyrryrrrrrr",
        "ryyrrryrrrrr",
        "rrrrryrrrrrr",
        "rrrryrrrrrrr",
        "rrrrrrrrrrrr",
        "rrrrrrrrrrrr",
        "rrrrrrrrrrrr",
    ),
    "Canada": (
        "rrrwwwwwwrrr",
        "rrrwwwrwwrrr",
        "rrrwrwrwrrrr",
        "rrrwrrrrrrrr",
        "rrrwwrrrwrrr",
        "rrrwrrrrrrrr",
        "rrrwwwrwwrrr",
        "rrrwwwwwwrrr",
    ),
    "Monaco": ("rrrrrrrrrrrr",) * 4 + ("wwwwwwwwwwww",) * 4,
    "Spain": ("rrrrrrrrrrrr",) * 2 + ("yyyyyyyyyyyy",) * 4 + ("rrrrrrrrrrrr",) * 2,
    "Austria": ("rrrrrrrrrrrr",) * 3 + ("wwwwwwwwwwww",) * 2 + ("rrrrrrrrrrrr",) * 3,
    "Belgium": ("kkkkyyyyrrrr",) * 8,
    "Hungary": ("rrrrrrrrrrrr",) * 3 + ("wwwwwwwwwwww",) * 2 + ("gggggggggggg",) * 3,
    "Netherlands": ("rrrrrrrrrrrr",) * 3 + ("wwwwwwwwwwww",) * 2 + ("bbbbbbbbbbbb",) * 3,
    "Italy": ("ggggwwwwrrrr",) * 8,
    "Mexico": (
        "ggggwwwwrrrr",
        "ggggwwwwrrrr",
        "ggggwwwwrrrr",
        "ggggwoowrrrr",
        "ggggwoowrrrr",
        "ggggwwwwrrrr",
        "ggggwwwwrrrr",
        "ggggwwwwrrrr",
    ),
    "Azerbaijan": (
        "llllllllllll",
        "llllllllllll",
        "rrrrrwrrrrrr",
        "rrrrwrrwrrrr",
        "rrrrwrrrrrrr",
        "rrrrrwrrrrrr",
        "gggggggggggg",
        "gggggggggggg",
    ),
    "Malaysia": (
        "bbbbbbrrrrrr",
        "bbyybbwwwwww",
        "byybbyrrrrrr",
        "bbyybbwwwwww",
        "bbbbbbrrrrrr",
        "wwwwwwwwwwww",
        "rrrrrrrrrrrr",
        "wwwwwwwwwwww",
    ),
    "Singapore": (
        "rrrrrrrrrrrr",
        "rwwrwrrrrrrr",
        "rwrrrwrrrrrr",
        "rwwrwrrrrrrr",
        "wwwwwwwwwwww",
        "wwwwwwwwwwww",
        "wwwwwwwwwwww",
        "wwwwwwwwwwww",
    ),
    "Brazil": (
        "gggggygggggg",
        "ggggyyyygggg",
        "gggyybbyyggg",
        "ggyybbbbyygg",
        "ggyybbbbyygg",
        "gggyybbyyggg",
        "ggggyyyygggg",
        "gggggygggggg",
    ),
    "Qatar": (
        "wwwmmmmmmmmm",
        "wwwwmmmmmmmm",
        "wwwmmmmmmmmm",
        "wwwwmmmmmmmm",
        "wwwmmmmmmmmm",
        "wwwwmmmmmmmm",
        "wwwmmmmmmmmm",
        "wwwwmmmmmmmm",
    ),
    "Bahrain": (
        "wwwrrrrrrrrr",
        "wwwwrrrrrrrr",
        "wwwrrrrrrrrr",
        "wwwwrrrrrrrr",
        "wwwrrrrrrrrr",
        "wwwwrrrrrrrr",
        "wwwrrrrrrrrr",
        "wwwwrrrrrrrr",
    ),
    "UAE": (
        "rrrggggggggg",
        "rrrggggggggg",
        "rrrggggggggg",
        "rrrwwwwwwwww",
        "rrrwwwwwwwww",
        "rrrkkkkkkkkk",
        "rrrkkkkkkkkk",
        "rrrkkkkkkkkk",
    ),
    "Saudi Arabia": (
        "gggggggggggg",
        "gggggggggggg",
        "ggwwwwwwwwgg",
        "gggggggggggg",
        "ggggwwwwgggg",
        "gggggggggggg",
        "gggggggggggg",
        "gggggggggggg",
    ),
}

FLAGS: dict[str, PixelArt] = {name: PixelArt(rows, _PALETTE) for name, rows in _ART.items()}
"""Flags by Jolpica country name. A country without one simply has no flag."""
ALIASES = {"United States": "USA", "United Kingdom": "UK", "United Arab Emirates": "UAE"}


def flag(country: str) -> PixelArt | None:
    return FLAGS.get(ALIASES.get(country, country))
