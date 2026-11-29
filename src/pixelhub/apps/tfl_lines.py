"""Line colours, display names and status wording for the TfL app.

Colours are the RGB values TfL publishes in its Colour Standard (Issue 11, sections
3, 5 and 6), used as plain facts to mark each line; no TfL logos or roundels are drawn.
The Northern line is black on paper; on an LED panel black is invisible, so it is
drawn as dim white. Names are shortened to fit a 128-pixel row.
"""

from __future__ import annotations

from pixelhub.sdk import RGB
from pixelhub.sdk.screen import ALERT, CAUTION, GOOD, LABEL

LINE_COLORS: dict[str, RGB] = {
    "bakerloo": (178, 99, 0),
    "central": (220, 36, 31),
    "circle": (255, 200, 10),
    "district": (0, 125, 50),
    "hammersmith-city": (245, 137, 166),
    "jubilee": (131, 141, 147),
    "metropolitan": (155, 0, 88),
    "northern": (150, 150, 150),  # black in print: dim white on a panel
    "piccadilly": (0, 25, 168),
    "victoria": (3, 155, 229),
    "waterloo-city": (118, 208, 189),
    "dlr": (0, 175, 173),
    "elizabeth": (96, 57, 158),
    "london-overground": (250, 123, 5),
    "liberty": (93, 96, 97),
    "lioness": (250, 166, 26),
    "mildmay": (0, 119, 173),
    "suffragette": (91, 189, 114),
    "weaver": (130, 58, 98),
    "windrush": (237, 27, 0),
    "tram": (95, 181, 38),
}
MODE_COLORS: dict[str, RGB] = {
    "bus": (220, 36, 31),
    "tube": (0, 25, 168),
    "dlr": (0, 175, 173),
    "elizabeth-line": (96, 57, 158),
    "overground": (250, 123, 5),
    "tram": (95, 181, 38),
}
SHORT_NAMES: dict[str, str] = {
    "hammersmith-city": "H'SMITH & CITY",
    "waterloo-city": "W'LOO & CITY",
    "elizabeth": "ELIZABETH",
}
ABBREVIATIONS: dict[str, str] = {
    "bakerloo": "BAK",
    "central": "CEN",
    "circle": "CIR",
    "district": "DIS",
    "hammersmith-city": "H&C",
    "jubilee": "JUB",
    "metropolitan": "MET",
    "northern": "NOR",
    "piccadilly": "PIC",
    "victoria": "VIC",
    "waterloo-city": "W&C",
    "dlr": "DLR",
    "elizabeth": "ELZ",
    "liberty": "LIB",
    "lioness": "LIO",
    "mildmay": "MIL",
    "suffragette": "SUF",
    "weaver": "WEA",
    "windrush": "WIN",
    "tram": "TRM",
}
SHORT_STATUS: dict[str, str] = {
    "Good Service": "GOOD",
    "Minor Delays": "MINOR DLY",
    "Severe Delays": "SEVERE DLY",
    "Part Suspended": "PART SUSP",
    "Suspended": "SUSPENDED",
    "Part Closure": "PART CLOSE",
    "Part Closed": "PART CLOSE",
    "Planned Closure": "CLOSED",
    "Closed": "CLOSED",
    "Service Closed": "NO SERVICE",
    "Reduced Service": "REDUCED",
    "Special Service": "SPECIAL",
    "Bus Service": "BUS SVC",
    "Diverted": "DIVERTED",
    "Change of frequency": "FREQ CHG",
    "Exit Only": "EXIT ONLY",
    "No Step Free Access": "NO STEPFREE",
    "Information": "INFO",
    "Issues Reported": "ISSUES",
    "Not Running": "NOT RUNNING",
    "No Issues": "NO ISSUES",
}
SEVERE = {1, 2, 3, 4, 5, 6, 11, 16}
"""Closures, suspensions and severe delays: red. Other problems are amber."""
QUIET = {20}
"""Service Closed: the line's normal overnight closure, shown dim."""
GOOD_SEVERITIES = {10, 18}


def line_color(line_id: str, mode: str) -> RGB:
    return LINE_COLORS.get(line_id) or MODE_COLORS.get(mode, LABEL)


def line_name(line_id: str, name: str) -> str:
    return SHORT_NAMES.get(line_id, name.upper())


def line_tag(line_id: str, line_name: str, mode: str) -> str:
    """A bus route as numbered (``N87``); a rail line as three letters (``VIC``)."""
    if mode == "bus":
        return line_name.upper()
    return ABBREVIATIONS.get(line_id, line_name[:3].upper())


def severity_color(severity: int) -> RGB:
    if severity in GOOD_SEVERITIES:
        return GOOD
    if severity in QUIET:
        return LABEL
    return ALERT if severity in SEVERE else CAUTION


def short_status(description: str) -> str:
    return SHORT_STATUS.get(description, description.upper())
