"""UK rail: the Rail Data Marketplace LDB provider (parsing, request shape, SSRF guard),
board logic, events, and every screen at 128x64 and 64x32.

``raildata_depboard_documented_shape.json`` is NOT a recording: no RDM key was
available. It follows the ``StationBoardWithDetails`` schema of the product's
published Swagger document (``20220120.LDBWebService``), with illustrative services.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image

from pixelhub.apps.uk_rail import UkRailApp, UkRailConfig
from pixelhub.apps.uk_rail_screens import expected, late_minutes, wrap
from pixelhub.providers.netguard import BlockedURLError
from pixelhub.providers.raildata import (
    DEFAULT_BASE_URL,
    RailDataBoard,
    SimulatedBoard,
    StationBoard,
    normalise_base_url,
    parse_board_json,
    plain_text,
    service_time,
)
from pixelhub.sdk import AppEvent, UpdateContext
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SIZES = ((128, 64), (64, 32))
KEY = {"rdm_ldb_api_key": "consumer-key"}
AT = datetime(2026, 11, 29, 14, 2, 0, tzinfo=UTC)
NOON = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
PAGE = 10


def kgx() -> StationBoard:
    text = (FIXTURES / "raildata_depboard_documented_shape.json").read_text(encoding="utf-8")
    return parse_board_json(text, "KGX")


def page_time(base: datetime, n: int, total: int) -> datetime:
    start = base - timedelta(seconds=base.timestamp() % (PAGE * total))
    return start + timedelta(seconds=PAGE * n + 1)


@dataclass
class EventTester(AppTester):
    events: list[AppEvent] = field(default_factory=list)

    def context(self) -> Any:
        return dataclasses.replace(
            super().context(), _emit_event=self.events.append, app_id=self.app.manifest.id
        )


async def render(
    config: UkRailConfig,
    data: Mapping[str, object],
    size: tuple[int, int],
    at: datetime,
    secrets: Mapping[str, str] = KEY,
) -> Image.Image:
    tester = AppTester(UkRailApp(config), now=at, data=data, secrets=secrets)
    await tester.start()
    return tester.render(*size, now=at).image


# -- parsing -------------------------------------------------------------------------------


def test_board_parses_from_documented_shape() -> None:
    board = kgx()
    assert (board.crs, board.name, board.platforms) == ("KGX", "London Kings Cross", True)
    assert [s.scheduled for s in board.services] == ["14:03", "14:06", "14:10", "14:15", "14:18"]
    leeds, cambridge, edinburgh, bus, peterborough = board.services
    assert leeds.place == "Leeds"
    assert (leeds.platform, leeds.coaches, leeds.operator_code) == ("4", 9, "GR")
    assert [p.name for p in leeds.calling_at] == ["Stevenage", "Peterborough", "Doncaster", "Leeds"]
    assert cambridge.delay_reason == "This train has been delayed by a points failure"
    assert edinburgh.cancelled
    assert edinburgh.via == "via York"
    assert edinburgh.cancel_reason is not None
    assert (bus.kind, bus.platform) == ("bus", None)
    assert peterborough.estimate == "Delayed"
    message = (
        "Disruption between Hitchin and Peterborough may cause delays of up to 20 minutes "
        "& cancellations."
    )
    assert board.messages == (message,)


def test_plain_text_and_service_times() -> None:
    assert plain_text("<p>A &amp; B <a href='x'>here</a></p>") == "A & B here"
    late_evening = datetime(2026, 11, 29, 23, 55, tzinfo=UTC)
    after_midnight = service_time("00:10", late_evening)
    assert after_midnight == datetime(2026, 11, 30, 0, 10, tzinfo=UTC)
    assert service_time("23:50", datetime(2026, 11, 30, 0, 5, tzinfo=UTC)) == datetime(
        2026, 11, 29, 23, 50, tzinfo=UTC
    )
    summer = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)  # BST: board times are UK local
    assert service_time("13:30", summer) == datetime(2026, 7, 1, 12, 30, tzinfo=UTC)
    assert service_time("On time", summer) is None


def test_expected_column_and_lateness() -> None:
    leeds, cambridge, edinburgh, _bus, peterborough = kgx().services
    assert expected(leeds)[0] == "ON TIME"
    assert expected(cambridge)[0] == "14:13"
    assert expected(edinburgh)[0] == "CANCELLED"
    assert expected(peterborough)[0] == "DELAYED"
    assert late_minutes(cambridge, AT) == 7


def test_wrap() -> None:
    assert wrap("one two three four", 4, 40) == ["one two", "three four"]
    assert wrap("supercalifragilistic", 4, 20) == ["super"]


def test_base_url_normalisation_and_validation() -> None:
    pasted = f"{DEFAULT_BASE_URL}/api/20220120/GetDepBoardWithDetails/{{crs}}"
    assert normalise_base_url(pasted) == DEFAULT_BASE_URL
    assert UkRailConfig(base_url=pasted + "/").base_url == DEFAULT_BASE_URL
    with pytest.raises(ValueError, match="https"):
        UkRailConfig(base_url="http://api1.raildata.org.uk/x/LDBWS")
    with pytest.raises(ValueError, match="CRS"):
        UkRailConfig(stations=["KINGS CROSS"])
    assert UkRailConfig(stations="kgx, man").stations == ["KGX", "MAN"]
    assert UkRailConfig(calling_at=" lds ").calling_at == "LDS"


# -- requests ------------------------------------------------------------------------------


def public(_host: str, _port: int) -> Any:
    async def answer() -> Sequence[str]:
        return ["93.184.216.34"]

    return answer()


def private(_host: str, _port: int) -> Any:
    async def answer() -> Sequence[str]:
        return ["10.0.0.7"]

    return answer()


async def test_request_shape_and_key_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = (FIXTURES / "raildata_depboard_documented_shape.json").read_bytes()
        return httpx.Response(200, content=body, headers={"content-type": "application/json"})

    provider = RailDataBoard(
        "kgx",
        api_key="consumer-key",
        filter_crs="lds",
        time_offset=10,
        time_window=90,
        rows=20,
        resolver=public,
        transport=httpx.MockTransport(handler),
    )
    async with httpx.AsyncClient() as unused:
        board = await provider.fetch(unused)
    assert len(board.services) == 5
    request = seen[0]
    assert request.headers["x-apikey"] == "consumer-key"
    assert request.headers["host"] == "api1.raildata.org.uk"
    assert request.url.path == (
        "/1010-live-departure-board-dep1_2/LDBWS/api/20220120/GetDepBoardWithDetails/KGX"
    )
    assert dict(request.url.params) == {
        "numRows": "9",
        "filterCrs": "LDS",
        "filterType": "to",
        "timeOffset": "10",
        "timeWindow": "90",
    }
    assert "consumer-key" not in str(provider.key)
    arrivals = RailDataBoard("KGX", api_key="k", kind="arrivals")
    assert arrivals.url().path.endswith("/GetArrBoardWithDetails/KGX")


async def test_rejected_key_and_private_base_url() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"fault": {"faultstring": "Invalid ApiKey"}})

    provider = RailDataBoard(
        "KGX", api_key="bad", resolver=public, transport=httpx.MockTransport(handler)
    )
    async with httpx.AsyncClient() as unused:
        with pytest.raises(httpx.HTTPStatusError):
            await provider.fetch(unused)
        lan = RailDataBoard(
            "KGX", api_key="k", base_url="https://rdm.example/LDBWS", resolver=private
        )
        with pytest.raises(BlockedURLError):
            await lan.fetch(unused)


def test_simulated_board_is_deterministic_and_varied() -> None:
    sim = SimulatedBoard("KGX", "departures")
    a, b = sim.sample(NOON), sim.sample(NOON)
    assert a == b
    services = [*a.services, *sim.sample(NOON + timedelta(hours=1)).services]
    assert any(s.cancelled for s in services)
    assert any(s.kind == "bus" for s in services)
    assert any((s.estimate or "")[:1].isdigit() for s in services)
    assert a.messages


# -- app logic -----------------------------------------------------------------------------


async def test_walking_time_hides_trains_you_cannot_catch() -> None:
    app = UkRailApp(UkRailConfig(stations=["KGX"], walk_minutes=8))
    shown = app.services(kgx(), AT)
    # 14:03 leaves before you get there; the 14:06 is running late (14:13), so it stays.
    assert [s.scheduled for s in shown] == ["14:06", "14:10", "14:15", "14:18"]


async def test_needs_stations_and_key() -> None:
    app = UkRailApp(UkRailConfig())
    tester = AppTester(app, now=AT, secrets=KEY)
    await tester.start()
    assert tester.subscriptions == {}
    assert app.health().status == "degraded"
    app = UkRailApp(UkRailConfig(stations=["KGX"]))
    tester = AppTester(app, now=AT)
    await tester.start()
    assert tester.subscriptions == {}
    keyed = AppTester(UkRailApp(UkRailConfig(stations=["KGX", "MAN"])), now=AT, secrets=KEY)
    await keyed.start()
    assert set(keyed.subscriptions) == {"raildata-ldb"}


async def test_events_are_deduplicated_and_state_is_json() -> None:
    config = UkRailConfig(stations=["KGX"], notify=True, delay_minutes=5)
    tester = EventTester(UkRailApp(config), now=AT, data={"raildata-ldb": kgx()}, secrets=KEY)
    await tester.start()
    kinds = sorted((e.kind, e.title) for e in tester.events)
    assert kinds == [
        ("rail.cancelled", "14:10 EDINBURGH CANCELLED"),
        ("rail.delayed", "14:06 CAMBRIDGE 7 MIN LATE"),
        ("rail.delayed", "14:18 PETERBOROUGH DELAYED"),
    ]
    cancelled = next(e for e in tester.events if e.kind == "rail.cancelled")
    assert cancelled.detail is not None
    assert "shortage of train crew" in cancelled.detail
    await tester.app.update(UpdateContext(AT + timedelta(seconds=15), lambda: None))
    assert len(tester.events) == 3
    state = tester.app.state()
    text = json.dumps(state)
    assert "consumer-key" not in text
    station = state["stations"][0]
    assert station["name"] == "London Kings Cross"
    assert station["services"][0]["expected_display"] == "ON TIME"
    assert station["services"][0]["calling_at"][-1]["name"] == "Leeds"


async def test_simulated_disruptions_do_not_trigger_live_alerts() -> None:
    config = UkRailConfig(stations=["KGX"], notify=True, delay_minutes=5)
    data = {"raildata-ldb": snapshot(kgx(), AT, simulated=True)}
    tester = EventTester(UkRailApp(config), now=AT, data=data, secrets=KEY)
    await tester.start()
    assert tester.events == []


# -- screens -------------------------------------------------------------------------------

PAGES = ("board", "detail", "detail_disrupted", "message")


@pytest.mark.parametrize(("n", "name"), list(enumerate(PAGES)))
@pytest.mark.parametrize("size", SIZES)
async def test_pages(tmp_path: Path, n: int, name: str, size: tuple[int, int]) -> None:
    config = UkRailConfig(stations=["KGX"])
    image = await render(config, {"raildata-ldb": kgx()}, size, page_time(AT, n, len(PAGES)))
    assert_golden(image, f"uk_rail_{name}_{size[0]}x{size[1]}", tmp_path)


@pytest.mark.parametrize("size", SIZES)
async def test_simulated(tmp_path: Path, size: tuple[int, int]) -> None:
    sim = SimulatedBoard("KGX", "departures").sample(NOON)
    data = {"raildata-ldb": snapshot(sim, NOON, simulated=True)}
    image = await render(UkRailConfig(stations=["KGX"]), data, size, page_time(NOON, 0, 4))
    assert_golden(image, f"uk_rail_sim_{size[0]}x{size[1]}", tmp_path)


def _http_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://api1.raildata.org.uk/x")
    return httpx.HTTPStatusError(
        "refused", request=request, response=httpx.Response(status, request=request)
    )


@pytest.mark.parametrize(
    ("name", "config", "data", "secrets", "size"),
    [
        ("nokey", UkRailConfig(stations=["KGX"]), {}, {}, (128, 64)),
        ("nokey", UkRailConfig(stations=["KGX"]), {}, {}, (64, 32)),
        ("nostations", UkRailConfig(), {}, KEY, (128, 64)),
        ("nostations", UkRailConfig(), {}, KEY, (64, 32)),
        (
            "rejected",
            UkRailConfig(stations=["KGX"]),
            {"raildata-ldb": _http_error(401)},
            KEY,
            (128, 64),
        ),
        (
            "rejected",
            UkRailConfig(stations=["KGX"]),
            {"raildata-ldb": _http_error(403)},
            KEY,
            (64, 32),
        ),
        ("waiting", UkRailConfig(stations=["KGX"]), {"raildata-ldb": None}, KEY, (128, 64)),
        (
            "error",
            UkRailConfig(stations=["KGX"]),
            {"raildata-ldb": httpx.ConnectTimeout("t")},
            KEY,
            (128, 64),
        ),
    ],
)
async def test_states(  # noqa: PLR0917 - one parameter per column of the table
    tmp_path: Path, name: str, config: UkRailConfig, data: Any, secrets: Any, size: Any
) -> None:
    image = await render(config, data, size, NOON, secrets)
    assert_golden(image, f"uk_rail_{name}_{size[0]}x{size[1]}", tmp_path)


async def test_stale_and_empty(tmp_path: Path) -> None:
    old = snapshot(kgx(), AT - timedelta(minutes=30), stale_after=timedelta(minutes=5))
    config = UkRailConfig(stations=["KGX"])
    image = await render(config, {"raildata-ldb": old}, (128, 64), page_time(AT, 0, 4))
    assert_golden(image, "uk_rail_stale_128x64", tmp_path)
    quiet = UkRailConfig(stations=["KGX"], show_details=False, show_messages=False)
    later = datetime(2026, 11, 29, 16, 0, tzinfo=UTC)
    image = await render(quiet, {"raildata-ldb": kgx()}, (128, 64), later)
    assert_golden(image, "uk_rail_empty_128x64", tmp_path)
