"""Offline GTFS Schedule fixtures. No network, disk extraction or calendar expansion."""

from datetime import UTC, datetime
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from pixelhub.providers.gtfs_schedule import parse_schedule

_TIMES = "trip_id,stop_id,stop_sequence,departure_time,pickup_type,stop_headsign\n"
_FILES = {
    "agency.txt": "agency_timezone\nAmerica/New_York\nAmerica/New_York\n",
    "stops.txt": "\ufeffstop_id,stop_name,stop_timezone\r\n"
    '007,"Café, North",Europe/London\r\n7,East,\n',
    "routes.txt": "route_id,route_short_name,route_long_name\nR,12,City Bus\nS,,Express\n",
    "trips.txt": "trip_id,route_id,trip_headsign\nL,R,Loop\nE,S,East\n",
    "stop_times.txt": _TIMES + "L,007,30,25:10:40,,\nL,007,0,9:12:00,0,West\nE,7,1,16:00:00,,\n",
}


def _archive(**changes: str | None) -> bytes:
    data = BytesIO()
    with ZipFile(data, "w", compression=ZIP_DEFLATED) as feed:
        for name, content in (_FILES | changes).items():
            if content is not None:
                feed.writestr(name, content)
    return data.getvalue()


def test_only_selected_stop_in_sequence_order_with_per_call_headsign() -> None:
    schedule = parse_schedule(_archive(), "007")
    assert schedule.stop_name == "Café, North"
    assert schedule.timezone == "America/New_York"
    assert set(schedule.calls) == {"L"}
    first, second = schedule.calls["L"]
    assert (first.sequence, first.route, first.headsign) == (0, "12", "West")
    assert (second.sequence, second.route, second.headsign) == (30, "12", "Loop")
    assert first.departure("20260530", schedule.timezone) == datetime(
        2026, 5, 30, 13, 12, tzinfo=UTC
    )
    assert second.departure("20261231", schedule.timezone) == datetime(
        2027, 1, 1, 6, 10, 40, tzinfo=UTC
    )
    assert parse_schedule(_archive(), "7").calls["E"][0].route == "Express"


def test_service_seconds_are_relative_to_local_noon_even_across_dst() -> None:
    feed = _archive(**{"stop_times.txt": _TIMES + "L,007,1,1:30:00,,\n"})
    call = parse_schedule(feed, "007").calls["L"][0]
    assert call.departure("20260308", "America/New_York") == datetime(2026, 3, 8, 5, 30, tzinfo=UTC)
    assert call.departure("20261101", "America/New_York") == datetime(
        2026, 11, 1, 6, 30, tzinfo=UTC
    )
    for invalid in (None, "", "2026-04-01", "2026W101", "20260229"):
        assert call.departure(invalid, "America/New_York") is None


@pytest.mark.parametrize("time", ["", "12:30", "24:60:00", "00:51:60", "-1:00:00"])
def test_missing_or_invalid_departure_keeps_metadata_for_absolute_predictions(time: str) -> None:
    feed = _archive(**{"stop_times.txt": _TIMES + f"L,007,1,{time},,\n"})
    call = parse_schedule(feed, "007").calls["L"][0]
    assert call.headsign == "Loop"
    assert call.departure("20260530", "UTC") is None


def test_frequency_template_is_not_a_scheduled_departure() -> None:
    feed = _archive(
        **{"frequencies.txt": "trip_id,start_time,end_time,headway_secs\nL,09:12:00,15:00:00,600\n"}
    )
    call = parse_schedule(feed, "007").calls["L"][0]
    assert call.departure("20260530", "UTC") is None


@pytest.mark.parametrize("pickup", ["1", "2", "3"])
def test_omit_drop_off_only_and_special_arrangements(pickup: str) -> None:
    feed = _archive(**{"stop_times.txt": _TIMES + f"L,007,1,10:00:00,{pickup},\n"})
    assert not parse_schedule(feed, "007").calls


@pytest.mark.parametrize(
    "changes",
    [
        {"routes.txt": None},
        {"routes.txt": "route_id\nQ\n"},
        {"routes.txt": "route_id\nR\nR\n"},
        {"trips.txt": "trip_id,route_id\nL,R\nL,S\n"},
        {"agency.txt": "agency_timezone\nBad/Timezone\n"},
        {"agency.txt": "agency_timezone\nUTC\nEurope/London\n"},
        {"stops.txt": "stop_id,stop_name\n7,Wrong\n"},
        {"stops.txt": "stop_id,stop_name\n007,West\n007,East\n"},
        {"stop_times.txt": "trip_id,stop_id\nL,007\n"},
        {"stop_times.txt": _TIMES + "L,007\n"},
        {"stop_times.txt": _TIMES + ",007,1,12:00:00,,\n"},
        {"stop_times.txt": _TIMES + "L,007,-1,12:00:00,,\n"},
        {"stop_times.txt": _TIMES + "L,007,1,12:00:00,,\n" * 2},
        {"stop_times.txt": _TIMES + "L,007,1,12:00:00,," + "W" * 100_000},
        {"stop_times.txt": _TIMES + 'L,007,1,12:00:00,,"unclosed\n'},
        {"stop_times.txt": _TIMES + 'L,007,1,12:00:00,,"two\nlines"\n'},
    ],
)
def test_reject_invalid_or_ambiguous_feed(changes: dict[str, str | None]) -> None:
    with pytest.raises(ValueError, match="GTFS"):
        parse_schedule(_archive(**changes), "007")


def test_invalid_zip() -> None:
    with pytest.raises(ValueError, match="GTFS"):
        parse_schedule(b"not a ZIP", "007")


def test_reject_too_many_zip_entries() -> None:
    with pytest.raises(ValueError, match="GTFS"):
        parse_schedule(_archive(**{f"{i}.txt": "" for i in range(1024)}), "007")


def test_selected_stop_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("pixelhub.providers.gtfs_schedule._MAX_CALLS", 1)
    with pytest.raises(ValueError, match="GTFS"):
        parse_schedule(_archive(), "007")
    assert parse_schedule(_archive(), "7").stop_name == "East"


def test_expansion_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("pixelhub.providers.gtfs_schedule._MAX_EXPANDED", 1024)
    feed = _archive(**{"stop_times.txt": _TIMES + "E,7,1,16:00:00,,\n" * 100})
    assert len(feed) < 1024
    with pytest.raises(ValueError, match="GTFS"):
        parse_schedule(feed, "007")


def test_absent_optional_columns_and_ondemand_window() -> None:
    feed = _archive(
        **{
            "stop_times.txt": "trip_id,stop_sequence,stop_id,departure_time,"
            "start_pickup_drop_off_window,end_pickup_drop_off_window\n"
            "L,1,007,16:45:00,,\nE,2,007,,07:15:00,08:00:00\n"
        }
    )
    schedule = parse_schedule(feed, "007")
    assert set(schedule.calls) == {"L"}
    assert schedule.calls["L"][0].headsign == "Loop"
