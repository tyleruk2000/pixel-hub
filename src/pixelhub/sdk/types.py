"""Reusable field types for app ``Config`` models.

Their JSON schemas carry a ``format`` hint so the web UI can offer a fitting
control (a colour picker, a time-zone list).
"""

from __future__ import annotations

import zoneinfo
from typing import Annotated

from pydantic import AfterValidator, WithJsonSchema


def check_time_zone(value: str) -> str:
    """Return ``value`` if it names an IANA time zone, else raise ``ValueError``."""
    try:
        zoneinfo.ZoneInfo(value)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"unknown IANA time zone {value!r}") from exc
    return value


TimeZoneName = Annotated[
    str,
    AfterValidator(check_time_zone),
    WithJsonSchema(
        {
            "type": "string",
            "format": "timezone",
            "description": "IANA time zone name",
            "examples": ["Europe/London"],
        }
    ),
]
"""Pydantic field type: an IANA time zone name such as ``Europe/London``."""
