"""GTFS TripUpdates against a small, fixed stop timetable."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from google.transit import gtfs_realtime_pb2 as gt

from pixelhub.providers.gtfs import Departure, Realtime, departures, parse_feed
from pixelhub.providers.gtfs_schedule import Call, Schedule
from pixelhub.providers.netguard import BlockedURLError

NOW = datetime(2026, 6, 3, 14, 0, tzinfo=UTC)
EPOCH = int(NOW.timestamp())
TABLE = Schedule("Centre", "UTC", {"trip": (Call(3, "7", "Pier", 14 * 3600 + 60),)})
URL = "https://example.org/updates.pb"


def feed() -> gt.FeedMessage:
    msg = gt.FeedMessage()
    msg.header.gtfs_realtime_version = "2.0"
    msg.header.timestamp = EPOCH
    t = msg.entity.add(id="test").trip_update.trip
    t.trip_id, t.start_date, t.route_id = "trip", "20260603", "r"
    return msg


def read(msg: gt.FeedMessage, schedule: Schedule | None = TABLE) -> tuple[Departure, ...]:
    return departures(parse_feed(msg.SerializeToString()), "stop", schedule)


def test_join_by_sequence_and_prefer_absolute_time() -> None:
    msg = feed()
    updates = msg.entity[0].trip_update.stop_time_update
    updates.add(stop_sequence=1, stop_id="other").departure.time = EPOCH + 20
    du = updates.add(stop_sequence=3).departure
    du.delay = 10
    assert read(msg) == (Departure("7", "Pier", NOW + timedelta(seconds=70), "estimated"),)
    du.time = EPOCH + 180
    assert read(msg)[0].when == NOW + timedelta(minutes=3)
    assert not read(msg, None)
    updates[1].stop_id = "stop"
    assert read(msg, None) == (Departure("r", "--", NOW + timedelta(minutes=3), "estimated"),)
    updates[1].stop_id = "wrong"
    assert not read(msg)


def test_cancellation_without_predictions_and_removed_service() -> None:
    msg = feed()
    tu = msg.entity[0].trip_update
    tu.trip.schedule_relationship = gt.TripDescriptor.CANCELED
    assert read(msg) == (Departure("7", "Pier", NOW + timedelta(minutes=1), "cancelled"),)
    assert not read(msg, None)
    tu.stop_time_update.add(stop_id="stop").departure.time = EPOCH + 300
    assert read(msg)[0].status == "cancelled"
    tu.trip.schedule_relationship = gt.TripDescriptor.DELETED
    assert not read(msg)


def test_no_departure_guess_from_arrival_missing_delay_or_skipped() -> None:
    msg = feed()
    tu = msg.entity[0].trip_update
    stop = tu.stop_time_update.add(stop_id="stop")
    stop.arrival.time = EPOCH + 140
    assert read(msg) == (Departure("7", "Pier", None, "unknown"),)
    stop.departure.delay = 0
    assert read(msg, None)[0].when is None
    assert read(msg)[0].when == NOW + timedelta(seconds=60)
    stop.schedule_relationship = gt.TripUpdate.StopTimeUpdate.NO_DATA
    assert read(msg)[0].when is None
    stop.schedule_relationship = gt.TripUpdate.StopTimeUpdate.SKIPPED
    assert read(msg)[0].status == "skipped"


def test_ignore_old_predictions_and_ambiguous_loop() -> None:
    msg = feed()
    tu = msg.entity[0].trip_update
    stop = tu.stop_time_update.add(stop_id="stop")
    stop.departure.delay = 10
    loop = Schedule("Centre", "UTC", {"trip": (*TABLE.calls["trip"], Call(8, "7", "Hill", 55000))})
    assert not read(msg, loop)
    stop.stop_sequence = 8
    assert read(msg, loop)[0].headsign == "Hill"
    tu.timestamp = EPOCH - 600
    assert not read(msg, loop)


def test_reject_snapshot_with_missing_clock_differential_or_damage() -> None:
    msg = feed()
    msg.header.incrementality = gt.FeedHeader.DIFFERENTIAL
    with pytest.raises(ValueError, match="GTFS"):
        read(msg)
    msg.header.ClearField("timestamp")
    msg.header.ClearField("incrementality")
    with pytest.raises(ValueError, match="GTFS"):
        read(msg)
    with pytest.raises(ValueError, match="GTFS"):
        parse_feed(b"not a feed")


async def test_public_requests_and_no_url_in_status() -> None:
    seen: list[str] = []

    async def public(host: str, _port: int) -> list[str]:
        seen.append(host)
        return ["93.184.216.34"]

    def handle(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=feed().SerializeToString())

    p = Realtime(URL, resolver=public, transport=httpx.MockTransport(handle))
    assert "example.org" not in str(p.key)
    assert p.key == Realtime(URL).key
    assert p.key != Realtime(URL + "2").key
    async with httpx.AsyncClient() as client:
        assert (await p.fetch(client)).as_of == NOW
    assert seen == ["example.org"]


def test_cancelled_service_is_not_a_vehicle_position() -> None:
    msg = feed()
    update = msg.entity[0].trip_update
    update.trip.schedule_relationship = gt.TripDescriptor.CANCELED
    update.timestamp = EPOCH - 1200
    assert read(msg)[0].status == "cancelled"


def test_missing_destination_is_unknown() -> None:
    msg = feed()
    msg.entity[0].trip_update.stop_time_update.add(stop_id="stop").departure.time = EPOCH + 30
    assert read(msg, Schedule("Centre", "UTC", {"trip": (Call(3, "7", ""),)}))[0].headsign == "--"


async def test_local_address_from_dns_is_never_contacted() -> None:

    async def local(_host: str, _port: int) -> list[str]:
        return ["127.0.0.1"]

    def unexpected(_request: httpx.Request) -> httpx.Response:
        pytest.fail("Local request should have been refused")

    p = Realtime(URL, resolver=local, transport=httpx.MockTransport(unexpected))
    async with httpx.AsyncClient() as client:
        with pytest.raises(BlockedURLError):
            await p.fetch(client)
