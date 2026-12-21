"""Mock API transport so requests, validation and ID selection are reproducible."""

from datetime import UTC, datetime

import httpx
import pytest

from pixelhub.providers.simbrief import SimBriefImportError, fetch_latest
from pixelhub.providers.vatsim import VatsimFeed


async def test_vatsim_snapshot_has_no_personal_names_and_matches_cid_first() -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://data.vatsim.net/v3/vatsim-data.json"
        return httpx.Response(
            200,
            json={
                "general": {"update_timestamp": "2026-11-29T23:38:14.0778692Z"},
                "pilots": [
                    {
                        "cid": 12,
                        "callsign": "PX1",
                        "name": "Test Name",
                        "latitude": 49.3,
                        "longitude": -2.3,
                        "altitude": 4000,
                        "groundspeed": 210,
                        "heading": 360,
                        "flight_plan": {"departure": "EGJJ", "arrival": "EGJB"},
                    },
                    {
                        "cid": 34,
                        "callsign": "PX2",
                        "latitude": 49.4,
                        "longitude": -2.4,
                        "altitude": 4300,
                        "groundspeed": 200,
                        "heading": 45,
                        "flight_plan": None,
                    },
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        network = await VatsimFeed().fetch(client)
    selected = network.find(12, "PX2")
    assert selected is not None
    assert selected.callsign == "PX1"
    assert selected.flight_plan is not None
    assert selected.flight_plan.departure == "EGJJ"
    assert "Test Name" not in str(network)
    assert network.find(None, "px2") is not None
    assert network.find(999, "PX2") is None


@pytest.mark.parametrize("time", ["2026-11-29T19:00:00Z", "1795978800"])
async def test_simbrief_query_and_defensive_ofp_parser(time: str) -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/xml.fetcher.php"
        assert dict(request.url.params) == {
            "username": "pilot alias",
            "client": "PixelHub",
            "json": "v2",
        }
        return httpx.Response(
            200,
            json={
                "origin": {"icao_code": "EGJJ", "pos_lat": "49.2", "pos_long": "-2.2"},
                "destination": {"icao_code": "EGJB", "pos_lat": "49.4", "pos_long": "-2.6"},
                "general": {"route": "PIXEL HUBSY", "route_distance": "28"},
                "params": {"units": "kgs"},
                "times": {"est_out": time, "est_in": {}},
                "fuel": {"plan_ramp": "2500"},
                "navlog": {
                    "fix": [
                        {"ident": "PIXEL", "pos_lat": "49.3", "pos_long": "-2.1"},
                        {"ident": "BAD", "pos_lat": {}, "pos_long": "-2.1"},
                    ]
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        plan = await fetch_latest(client, "pilot alias")
    assert (plan.origin, plan.destination, plan.route_nm) == ("EGJJ", "EGJB", 28)
    assert plan.departure_at == datetime(2026, 11, 29, 19, tzinfo=UTC)
    assert plan.arrival_at is None
    assert plan.block_fuel == 2500
    assert plan.fuel_units == "kgs"
    assert [fix.ident for fix in plan.fixes] == ["PIXEL"]


async def test_simbrief_unknown_user_produces_a_safe_error() -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _request: httpx.Response(400))
    ) as client:
        with pytest.raises(SimBriefImportError, match="no flight plan"):
            await fetch_latest(client, "test")
