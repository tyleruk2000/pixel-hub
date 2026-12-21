"""TfL: the Unified API providers (parsing real recordings, request shape), the status
board ordering, arrivals, events, and every screen at 128x64 and 64x32.

Fixtures are real answers recorded on 2026-11-29 at 01:37 UTC (a weekend night with
planned closures): ``tfl_line_status.json`` (``/Line/Mode/tube,dlr,overground,
elizabeth-line/Status``), ``tfl_arrivals_490014585N.json`` (a Trafalgar Square bus
stop) and ``tfl_arrivals_940GZZLUOXC.json`` (Oxford Circus).
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image

from pixelhub.apps.tfl import TflApp, TflConfig, minutes_text, status_rows, stop_title
from pixelhub.apps.tfl_lines import line_color, severity_color, short_status
from pixelhub.providers.tfl import (
    Line,
    LineState,
    LineStatus,
    SimulatedArrivals,
    SimulatedLineStatus,
    StopArrivals,
    TflArrivals,
    TflLineStatus,
    parse_arrivals_json,
    parse_status_json,
)
from pixelhub.sdk import AppEvent, UpdateContext
from pixelhub.sdk.screen import ALERT, CAUTION, GOOD, LABEL
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SIZES = ((128, 64), (64, 32))
AT = datetime(2026, 11, 29, 1, 37, 15, tzinfo=UTC)
NOON = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
PAGE = 8
MODES = ["tube", "dlr", "overground", "elizabeth-line"]


def text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def status() -> LineStatus:
    return parse_status_json(text("tfl_line_status.json"))


def bus() -> StopArrivals:
    return parse_arrivals_json("490014585N", text("tfl_arrivals_490014585N.json"))


def tube() -> StopArrivals:
    return parse_arrivals_json("940GZZLUOXC", text("tfl_arrivals_940GZZLUOXC.json"))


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
    config: TflConfig, data: Mapping[str, object], size: tuple[int, int], at: datetime
) -> Image.Image:
    tester = AppTester(TflApp(config), now=at, data=data)
    await tester.start()
    return tester.render(*size, now=at).image


# -- parsing -------------------------------------------------------------------------------


def test_line_status_parses() -> None:
    lines = {line.id: line for line in status().lines}
    assert len(lines) == 19
    assert {"liberty", "lioness", "mildmay", "suffragette", "weaver", "windrush"} <= set(lines)
    assert lines["elizabeth"].mode == "elizabeth-line"
    assert lines["central"].good
    circle = lines["circle"]
    assert [s.severity for s in circle.statuses] == [5, 20]
    assert circle.worst is not None
    assert circle.worst.description == "Part Closure"  # worse than the overnight closure
    piccadilly = lines["piccadilly"].worst
    assert piccadilly is not None
    assert piccadilly.description == "Part Suspended"
    assert piccadilly.reason is not None
    assert piccadilly.reason.startswith("Piccadilly Line:")


def test_arrivals_parse() -> None:
    stop = bus()
    assert stop.stop_name == "Whitehall / Trafalgar Square"
    assert len(stop.arrivals) == 18
    times = [a.expected for a in stop.arrivals]
    assert times == sorted(times)
    first = stop.arrivals[0]
    assert (first.line, first.mode, first.destination) == ("N87", "bus", "Kingston")
    station = tube()
    assert station.stop_name == "Oxford Circus Underground Station"
    assert station.arrivals[0].line_id == "victoria"
    assert station.arrivals[0].platform == "Northbound - Platform 6"


async def test_request_shape_and_app_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        name = (
            "tfl_line_status.json" if "Line" in request.url.path else "tfl_arrivals_490014585N.json"
        )
        return httpx.Response(200, text=text(name))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        lines = await TflLineStatus(["tube", "dlr"], app_key="secret").fetch(client)
        stop = await TflArrivals("490014585N").fetch(client)
    assert len(lines.lines) == 19
    assert len(stop.arrivals) == 18
    assert str(seen[0].url) == "https://api.tfl.gov.uk/Line/Mode/dlr,tube/Status?app_key=secret"
    assert str(seen[1].url) == "https://api.tfl.gov.uk/StopPoint/490014585N/Arrivals"
    assert "secret" not in str(TflLineStatus(["tube"], app_key="secret").key)


def test_simulated_sources_are_deterministic() -> None:
    sim = SimulatedLineStatus(MODES)
    assert sim.sample(NOON) == sim.sample(NOON)
    assert any(not line.good for line in sim.sample(NOON).lines)
    night = sim.sample(datetime(2026, 11, 29, 2, 0, tzinfo=UTC))
    assert all(
        line.worst and line.worst.severity == 20 for line in night.lines if line.mode == "tube"
    )
    arrivals = SimulatedArrivals("X").sample(NOON)
    assert arrivals == SimulatedArrivals("X").sample(NOON)
    assert all(a.expected > NOON for a in arrivals.arrivals)


# -- board logic ---------------------------------------------------------------------------


def test_status_rows_put_disruptions_first_and_collapse_the_rest() -> None:
    rows = status_rows(status(), ["victoria", "northern"])
    lines = [r.line.id for r in rows if r.line is not None]
    assert lines[:2] == ["northern", "piccadilly"]  # part suspended; favourites first
    assert lines[-1] == "victoria"  # a favourite with good service is still listed
    assert "bakerloo" not in lines  # closed overnight: summarised, not a disruption
    summaries = [(r.count, r.closed) for r in rows if r.line is None]
    assert summaries == [(6, True), (3, False)]


def test_colours_and_wording() -> None:
    assert severity_color(10) == GOOD
    assert severity_color(9) == CAUTION
    assert severity_color(6) == ALERT
    assert severity_color(20) == LABEL
    assert line_color("victoria", "tube") == (3, 155, 229)
    assert line_color("northern", "tube") != (0, 0, 0)  # black would not light up
    assert line_color("n87", "bus") == (220, 36, 31)
    assert short_status("Part Suspended") == "PART SUSP"
    assert stop_title("Oxford Circus Underground Station", "X") == "OXFORD CIRCUS"


def test_minutes() -> None:
    first = bus().arrivals[0]
    assert minutes_text(first, first.expected - timedelta(seconds=59)) == "DUE"
    assert minutes_text(first, first.expected - timedelta(seconds=150)) == "2M"


def test_config_validation() -> None:
    config = TflConfig(favourite_lines="Victoria, elizabeth", stops="490014585n 940GZZLUOXC")
    assert config.favourite_lines == ["victoria", "elizabeth"]
    assert config.stops == ["490014585N", "940GZZLUOXC"]
    with pytest.raises(ValueError, match="StopPoint"):
        TflConfig(stops=["oxford circus!"])
    schema = TflConfig.model_json_schema()
    assert schema["properties"]["modes"]["uniqueItems"] is True  # toggles in the web form


# -- events and state ----------------------------------------------------------------------


def _with(line_id: str, severity: int, description: str) -> LineStatus:
    lines = tuple(
        line.model_copy(
            update={"statuses": (LineState(severity=severity, description=description),)}
        )
        if line.id == line_id
        else line
        for line in status().lines
    )
    return LineStatus(lines=lines)


async def test_disruption_events_for_favourite_lines() -> None:
    config = TflConfig(favourite_lines=["victoria", "bakerloo"], notify=True)
    tester = EventTester(TflApp(config), now=AT, data={"tfl-status": status()})
    await tester.start()
    assert tester.events == []  # Victoria good, Bakerloo only closed for the night
    sub = tester.subscriptions["tfl-status"]
    sub.set(snapshot(_with("victoria", 6, "Severe Delays"), AT, simulated=True))
    await tester.app.update(UpdateContext(AT, lambda: None))
    assert not tester.events
    sub.set(_with("victoria", 6, "Severe Delays"))
    await tester.app.update(UpdateContext(AT, lambda: None))
    await tester.app.update(UpdateContext(AT + timedelta(minutes=2), lambda: None))
    assert [e.title for e in tester.events] == ["VICTORIA SEVERE DELAYS"]
    assert tester.events[0].kind == "tfl.disruption"
    assert tester.events[0].dedupe_key == "tfl:victoria:6"
    sub.set(_with("victoria", 10, "Good Service"))
    await tester.app.update(UpdateContext(AT + timedelta(minutes=4), lambda: None))
    sub.set(_with("victoria", 6, "Severe Delays"))
    await tester.app.update(UpdateContext(AT + timedelta(minutes=6), lambda: None))
    assert len(tester.events) == 2  # re-armed after good service
    state = tester.app.state()
    json.dumps(state)
    assert state["status"]["lines"][0]["color"] == "#b26300"
    assert state["attribution"].startswith("Powered by TfL Open Data")


# -- screens -------------------------------------------------------------------------------


@pytest.mark.parametrize("n", [0, 1, 2])
@pytest.mark.parametrize("size", SIZES)
async def test_status_pages(tmp_path: Path, n: int, size: tuple[int, int]) -> None:
    config = TflConfig(favourite_lines=["victoria", "northern"])
    pages = 3 if size == (128, 64) else 4
    image = await render(config, {"tfl-status": status()}, size, page_time(AT, n, pages))
    assert_golden(image, f"tfl_status{n}_{size[0]}x{size[1]}", tmp_path)


@pytest.mark.parametrize(("name", "stop"), [("bus", "490014585N"), ("tube", "940GZZLUOXC")])
@pytest.mark.parametrize("size", SIZES)
async def test_arrivals(tmp_path: Path, name: str, stop: str, size: tuple[int, int]) -> None:
    data = bus() if name == "bus" else tube()
    config = TflConfig(show_status=False, stops=[stop])
    image = await render(config, {"tfl-arrivals": data}, size, page_time(AT, 0, 4))
    assert_golden(image, f"tfl_{name}_{size[0]}x{size[1]}", tmp_path)


async def test_simulated(tmp_path: Path) -> None:
    sim = SimulatedLineStatus(MODES).sample(NOON)
    data = {"tfl-status": snapshot(sim, NOON, simulated=True)}
    image = await render(TflConfig(), data, (128, 64), NOON)
    assert_golden(image, "tfl_sim_status_128x64", tmp_path)
    arrivals = SimulatedArrivals("490014585N").sample(NOON)
    config = TflConfig(show_status=False, stops=["490014585N"])
    image = await render(
        config, {"tfl-arrivals": snapshot(arrivals, NOON, simulated=True)}, (64, 32), NOON
    )
    assert_golden(image, "tfl_sim_arrivals_64x32", tmp_path)


async def test_all_good_and_empty_stop(tmp_path: Path) -> None:
    good = LineStatus(
        lines=tuple(
            Line(
                id=line_id,
                name=line_id.title(),
                mode="tube",
                statuses=(LineState(severity=10, description="Good Service"),),
            )
            for line_id in ("central", "victoria", "jubilee")
        )
    )
    image = await render(TflConfig(), {"tfl-status": good}, (128, 64), NOON)
    assert_golden(image, "tfl_allgood_128x64", tmp_path)
    empty = StopArrivals(stop_id="490014585N", stop_name="Whitehall / Trafalgar Square")
    config = TflConfig(show_status=False, stops=["490014585N"])
    image = await render(config, {"tfl-arrivals": empty}, (128, 64), NOON)
    assert_golden(image, "tfl_noarrivals_128x64", tmp_path)


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("waiting", None),
        ("error", httpx.ConnectError("refused")),
        ("stale", "stale"),
    ],
)
async def test_data_states(tmp_path: Path, name: str, data: object) -> None:
    if data == "stale":
        data = snapshot(status(), AT - timedelta(hours=1), stale_after=timedelta(minutes=15))
    image = await render(TflConfig(), {"tfl-status": data}, (128, 64), AT)
    assert_golden(image, f"tfl_{name}_128x64", tmp_path)


async def test_nothing_configured(tmp_path: Path) -> None:
    image = await render(TflConfig(show_status=False), {}, (64, 32), NOON)
    assert_golden(image, "tfl_nothing_64x32", tmp_path)
