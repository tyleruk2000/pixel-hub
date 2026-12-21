"""A single-stop index into a GTFS Schedule ZIP for matching TripUpdates.

No calendar expansion. Only the realtime feed identifies operating trips.
See https://gtfs.org/documentation/schedule/reference/.
"""

from __future__ import annotations

import csv
import re
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from io import BytesIO, TextIOWrapper
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_MAX_EXPANDED = 300 * 1024 * 1024
_MAX_FILES = 1024
_MAX_LINE = 64 * 1024
_MAX_CALLS = 25_000
_MAX_FIELD = 512


@dataclass(frozen=True, slots=True)
class Call:
    sequence: int
    route: str
    headsign: str
    seconds: int | None = None

    def departure(self, start_date: str | None, timezone: str) -> datetime | None:
        """Return UTC only for a dated, scheduled call. Never infer the service day."""
        if self.seconds is None or not start_date or not re.fullmatch(r"[0-9]{8}", start_date):
            return None
        try:
            # GTFS times count elapsed seconds from noon minus 12 hours. Do the
            # arithmetic in UTC to preserve elapsed time across DST transitions.
            noon = datetime.combine(date.fromisoformat(start_date), time(12), ZoneInfo(timezone))
            return noon.astimezone(UTC) + timedelta(seconds=self.seconds, hours=-12)
        except (ValueError, ZoneInfoNotFoundError, OverflowError):
            return None


@dataclass(frozen=True, slots=True)
class Schedule:
    stop_name: str
    timezone: str
    calls: dict[str, tuple[Call, ...]]


def _lines(stream: TextIOWrapper) -> Iterator[str]:
    while line := stream.readline(_MAX_LINE + 1):
        if len(line) > _MAX_LINE:
            raise ValueError("GTFS row too long")
        # GTFS forbids embedded newlines. Stop csv.reader from joining an
        # unbounded number of lines into a single quoted record.
        if line.count('"') % 2:
            raise ValueError("Unbalanced quotes in GTFS row")
        yield line


def _rows(
    feed: ZipFile, name: str, *required: str, stop_id: str | None = None
) -> Iterator[dict[str, str]]:
    with feed.open(name) as raw, TextIOWrapper(raw, encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(_lines(stream), strict=True)
        columns = next(reader, [])
        if len(columns) != len(set(columns)) or not set(required).issubset(columns):
            raise ValueError(f"Invalid GTFS columns in {name}")
        # Avoid building dictionaries for millions of unrelated stop times.
        index = columns.index("stop_id") if stop_id is not None else None
        for values in reader:
            if not values:
                continue
            if len(values) != len(columns):
                raise ValueError(f"Invalid GTFS row in {name}")
            if index is None or values[index] == stop_id:
                yield dict(zip(columns, values, strict=True))


def _seconds(value: str) -> int | None:
    if not re.fullmatch(r"[0-9]{1,2}:[0-5][0-9]:[0-5][0-9]", value):
        return None
    hours, minutes, seconds = map(int, value.split(":"))
    return hours * 3600 + minutes * 60 + seconds


def _stop_times(feed: ZipFile, stop_id: str) -> dict[str, dict[int, tuple[str, int | None]]]:
    times: dict[str, dict[int, tuple[str, int | None]]] = {}
    rows = _rows(feed, "stop_times.txt", "trip_id", "stop_id", "stop_sequence", stop_id=stop_id)
    for count, row in enumerate(rows, 1):
        if count > _MAX_CALLS:
            raise ValueError("Too many GTFS calls at this stop")
        if (
            row.get("pickup_type", "") not in ("", "0")
            or row.get("start_pickup_drop_off_window")
            or row.get("end_pickup_drop_off_window")
        ):
            continue
        trip = row["trip_id"]
        headsign = row.get("stop_headsign", "")
        if not trip or max(len(trip), len(headsign)) > _MAX_FIELD:
            raise ValueError("Invalid GTFS trip or headsign")
        if not re.fullmatch(r"[0-9]{1,10}", row["stop_sequence"]):
            raise ValueError("Invalid GTFS stop sequence")
        sequence = int(row["stop_sequence"])
        calls = times.setdefault(trip, {})
        if sequence in calls:
            raise ValueError("Duplicate GTFS stop sequence")
        calls[sequence] = headsign, _seconds(row.get("departure_time", ""))
    return times


def _calls(feed: ZipFile, stop_id: str) -> dict[str, tuple[Call, ...]]:
    times = _stop_times(feed, stop_id)
    # Frequency trips supply a template. Individual runs need absolute predictions.
    templates = set()
    if "frequencies.txt" in feed.namelist():
        templates = {
            row["trip_id"]
            for row in _rows(feed, "frequencies.txt", "trip_id")
            if row["trip_id"] in times
        }
    trips: dict[str, tuple[str, str]] = {}
    for row in _rows(feed, "trips.txt", "trip_id", "route_id"):
        trip = row["trip_id"]
        if trip in times:
            route, headsign = row["route_id"], row.get("trip_headsign", "")
            if trip in trips or not route or max(len(route), len(headsign)) > _MAX_FIELD:
                raise ValueError("Invalid GTFS trip")
            trips[trip] = route, headsign
    routes = dict.fromkeys((route for route, _ in trips.values()), "")
    for row in _rows(feed, "routes.txt", "route_id"):
        route = row["route_id"]
        if route in routes:
            label = row.get("route_short_name") or row.get("route_long_name") or route
            if routes[route] or len(label) > _MAX_FIELD:
                raise ValueError("Invalid GTFS route")
            routes[route] = label
    if len(trips) != len(times) or not all(routes.values()):
        raise ValueError("GTFS stop times reference missing trips or routes")
    return {
        trip: tuple(
            Call(seq, routes[route], override or headsign, None if trip in templates else seconds)
            for seq, (override, seconds) in sorted(times[trip].items())
        )
        for trip, (route, headsign) in trips.items()
    }


def _index(feed: ZipFile, stop_id: str) -> Schedule:
    files = feed.infolist()
    if len(files) != len(set(feed.namelist())) or sum(f.file_size for f in files) > _MAX_EXPANDED:
        raise ValueError("GTFS ZIP has duplicate files or exceeds the expansion limit")
    if any(f.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or f.flag_bits & 1 for f in files):
        raise ValueError("Unsupported GTFS ZIP encoding")
    timezone = ""
    for agency in _rows(feed, "agency.txt", "agency_timezone"):
        zone = agency["agency_timezone"]
        if not zone or (timezone and timezone != zone):
            raise ValueError("Expected one GTFS agency timezone")
        timezone = zone
    try:
        ZoneInfo(timezone)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("Invalid GTFS agency timezone") from exc
    name = ""
    for stop in _rows(feed, "stops.txt", "stop_id", "stop_name", stop_id=stop_id):
        if name:
            raise ValueError("Duplicate GTFS stop")
        name = stop["stop_name"] or stop_id
    if not name:
        raise ValueError("Stop not found in GTFS schedule")
    return Schedule(name, timezone, _calls(feed, stop_id))


def parse_schedule(payload: bytes, stop_id: str) -> Schedule:
    """Read the static ZIP in memory. Raise ValueError for an unusable timetable."""
    # Bound central directory entries before ZipFile allocates one object per
    # entry. Counting signatures is a conservative upper bound.
    if payload.count(b"PK\x01\x02") > _MAX_FILES:
        raise ValueError("Too many files in GTFS ZIP")
    try:
        with ZipFile(BytesIO(payload)) as feed:
            return _index(feed, stop_id)
    except (
        BadZipFile,
        EOFError,
        KeyError,
        UnicodeError,
        csv.Error,
        zlib.error,
        RuntimeError,
    ) as exc:
        raise ValueError("Invalid GTFS schedule archive") from exc
