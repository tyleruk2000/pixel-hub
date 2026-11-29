"""Local wall-clock times in the configured zone, including daylight-saving changes.

A wall time that does not exist (the hour skipped when clocks go forward) is
taken as that many minutes after the change, as cron does: ``02:30`` on a day
that jumps from 02:00 to 03:00 happens at 03:30. A wall time that happens twice
(clocks go back) means its first occurrence.
"""

from __future__ import annotations

import zoneinfo
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from pathlib import Path

HOST_ZONE_FILE = Path("/etc/localtime")


def at_local(day: date, minute: int, tz: tzinfo) -> datetime:
    """The UTC instant at which the wall clock in ``tz`` reads ``minute`` on ``day``."""
    wall = datetime.combine(day, time(minute // 60, minute % 60), tzinfo=tz)
    return wall.astimezone(UTC)  # fold=0: first occurrence; gaps shift forward


def local_date(instant: datetime, tz: tzinfo) -> date:
    return instant.astimezone(tz).date()


def days_around(instant: datetime, tz: tzinfo, before: int, after: int) -> list[date]:
    """Local dates from ``before`` days before ``instant`` to ``after`` days after."""
    today = local_date(instant, tz)
    return [today + timedelta(days=offset) for offset in range(-before, after + 1)]


def host_zone(now: datetime) -> tzinfo:
    """The host's zone with its DST rules where readable (``/etc/localtime``), else its
    current fixed offset."""
    try:
        with HOST_ZONE_FILE.open("rb") as fh:
            return zoneinfo.ZoneInfo.from_file(fh, key="localtime")
    except (OSError, ValueError):
        return now.astimezone().tzinfo or UTC
