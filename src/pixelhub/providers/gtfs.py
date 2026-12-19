"""Shared, public GTFS Realtime feeds and optional stop-specific timetable lookups."""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import httpx
from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2 as gt

from pixelhub.providers.base import Provider
from pixelhub.providers.gtfs_schedule import Call, Schedule, parse_schedule
from pixelhub.providers.netguard import Resolver, guarded_client, read_limited, system_resolver

MAX_AGE = timedelta(minutes=2)
MAX_MESSAGE = 4 * 1024 * 1024
MAX_ARCHIVE = 48 * 1024 * 1024
MAX_ENTITIES = 25_000
MASSDOT = "https://cdn.mbta.com/realtime/TripUpdates.pb"
TIMETABLE = "https://cdn.mbta.com/MBTA_GTFS.zip"


@dataclass(frozen=True, slots=True)
class Departure:
    route: str
    headsign: str
    when: datetime | None
    status: Literal["estimated", "cancelled", "skipped", "unknown"]


@dataclass(frozen=True, slots=True)
class Board:
    stop: str
    timezone: str
    as_of: datetime | None
    departures: tuple[Departure, ...]


@dataclass(frozen=True, slots=True, eq=False)
class Feed:
    """One snapshot shared by all stops. Only the decoder reads the protobuf."""

    as_of: datetime
    _message: gt.FeedMessage | None = None


def _timestamp(seconds: int) -> datetime | None:
    try:
        return datetime.fromtimestamp(seconds, UTC) if seconds > 0 else None
    except (OverflowError, ValueError, OSError):
        return None


def parse_feed(payload: bytes) -> Feed:
    if len(payload) > MAX_MESSAGE:
        raise ValueError("GTFS feed is too large")
    try:
        message = gt.FeedMessage.FromString(payload)
    except DecodeError:
        raise ValueError("Invalid GTFS Realtime protobuf") from None
    header = message.header
    at = _timestamp(header.timestamp)
    if (
        not message.IsInitialized()
        or not at
        or header.incrementality != gt.FeedHeader.FULL_DATASET
        or len(message.entity) > MAX_ENTITIES
        or header.gtfs_realtime_version != "2.0"
    ):
        raise ValueError("Expected a timestamped GTFS Realtime 2.0 full dataset")
    return Feed(at, message)


def _match(update: gt.TripUpdate.StopTimeUpdate, calls: tuple[Call, ...], stop: str) -> Call | None:
    if update.stop_id and update.stop_id != stop:
        return None
    if update.HasField("stop_sequence"):
        return next((c for c in calls if c.sequence == update.stop_sequence), None)
    return calls[0] if update.stop_id == stop and len(calls) == 1 else None


def _row(
    trip: gt.TripDescriptor, stop: gt.TripUpdate.StopTimeUpdate, call: Call | None, zone: str
) -> Departure:
    route = (call.route if call else trip.route_id) or "--"
    headsign = call.headsign if call and call.headsign else "--"
    scheduled = call.departure(trip.start_date, zone) if call else None
    if stop.schedule_relationship == gt.TripUpdate.StopTimeUpdate.SKIPPED:
        return Departure(route, headsign, scheduled, "skipped")
    event = stop.departure
    when = None
    if stop.schedule_relationship != gt.TripUpdate.StopTimeUpdate.NO_DATA:
        if event.HasField("time"):
            when = _timestamp(event.time)
        elif scheduled and event.HasField("delay"):
            when = scheduled + timedelta(seconds=event.delay)
    return Departure(route, headsign, when, "estimated" if when else "unknown")


def departures(feed: Feed, stop_id: str, schedule: Schedule | None) -> tuple[Departure, ...]:
    """Use explicit predictions for this stop. Never substitute arrivals or scheduled times."""
    if feed._message is None:
        return (
            Departure("8", "Market Street", feed.as_of + timedelta(minutes=3), "estimated"),
            Departure("15", "River Park", feed.as_of + timedelta(minutes=8), "estimated"),
            Departure("22", "North Station", feed.as_of + timedelta(minutes=11), "cancelled"),
            Departure("8", "Market Street", feed.as_of + timedelta(minutes=17), "estimated"),
        )
    result: list[Departure] = []
    for entity in feed._message.entity:
        if not entity.HasField("trip_update") or entity.is_deleted:
            continue
        tu = entity.trip_update
        trip = tu.trip
        if trip.schedule_relationship == gt.TripDescriptor.DELETED:
            continue
        zone = schedule.timezone if schedule else "UTC"
        calls = schedule.calls.get(trip.trip_id, ()) if schedule else ()
        if trip.schedule_relationship == gt.TripDescriptor.CANCELED:
            result.extend(
                Departure(
                    c.route, c.headsign or "--", c.departure(trip.start_date, zone), "cancelled"
                )
                for c in calls
            )
            continue
        # The vehicle timestamp dates predictions, not an explicit cancellation.
        at = _timestamp(tu.timestamp) if tu.HasField("timestamp") else feed.as_of
        if at is None or abs(feed.as_of - at) > MAX_AGE:
            continue
        scheduled = (
            schedule is not None and trip.schedule_relationship == gt.TripDescriptor.SCHEDULED
        )
        if scheduled and not calls:
            continue
        for update in tu.stop_time_update:
            call = _match(update, calls, stop_id)
            if call is not None or (not scheduled and update.stop_id == stop_id):
                result.append(_row(trip, update, call, zone))
    return tuple(sorted(result, key=lambda d: (d.when is None, d.when)))


@dataclass(frozen=True, slots=True)
class _Download:
    url: str
    resolver: Resolver = system_resolver
    transport: httpx.AsyncBaseTransport | None = None

    @property
    def key(self) -> str:
        return hashlib.sha256(self.url.encode()).hexdigest()

    async def read(self, limit: int) -> bytes:
        async with (
            guarded_client(
                resolver=self.resolver, inner=self.transport, timeout=30, max_redirects=0
            ) as guarded,
            guarded.stream("GET", self.url) as response,
        ):
            response.raise_for_status()
            return await read_limited(response, limit)


class _Demo:
    def sample(self, now: datetime) -> Feed:
        return Feed(now.replace(second=0, microsecond=0))


class Realtime(Provider[Feed]):
    id = "gtfs-realtime"
    source = "GTFS Realtime"
    refresh_interval = timedelta(seconds=30)
    stale_after = MAX_AGE
    backoff_base = refresh_interval

    def __init__(
        self,
        url: str,
        *,
        resolver: Resolver = system_resolver,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._download = _Download(url, resolver, transport)

    @property
    def params(self) -> tuple[str]:
        return (self._download.key,)

    async def fetch(self, client: httpx.AsyncClient) -> Feed:
        del client
        return await asyncio.to_thread(parse_feed, await self._download.read(MAX_MESSAGE))

    def simulated(self) -> _Demo:
        return _Demo()


class _SampleSchedule:
    def sample(self, now: datetime) -> Schedule:
        del now
        return Schedule("Market Square", "UTC", {})


class Timetable(Provider[Schedule]):
    id = "gtfs-schedule"
    source = "GTFS Schedule"
    refresh_interval = timedelta(days=1)
    stale_after = timedelta(days=2)
    timeout = timedelta(seconds=120)
    backoff_base = timedelta(minutes=5)

    def __init__(self, url: str, stop_id: str) -> None:
        self._download = _Download(url)
        self.stop_id = stop_id

    @property
    def params(self) -> tuple[str, str]:
        return self._download.key, self.stop_id

    async def fetch(self, client: httpx.AsyncClient) -> Schedule:
        del client
        payload = await self._download.read(MAX_ARCHIVE)
        return await asyncio.to_thread(parse_schedule, payload, self.stop_id)

    def simulated(self) -> _SampleSchedule:
        return _SampleSchedule()
