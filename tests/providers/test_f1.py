"""F1 providers: Jolpica season and OpenF1 session parsing from recorded real responses,
request shapes, the paid live-timing login (mocked: unverified against the real service),
the compact recording format and circuit simplification."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TypeVar
from urllib.parse import parse_qs, unquote

import httpx
import pytest
from pydantic import BaseModel

from pixelhub.apps.f1.race import TrackStatus, crossed, format_gap, moment, track_status
from pixelhub.apps.f1.track import Transform, outline_for, outlines, rdp
from pixelhub.providers.f1.jolpica import JolpicaSeason, SimulatedSeason, parse_season
from pixelhub.providers.f1.openf1 import (
    TOKEN_URL,
    OpenF1AuthError,
    OpenF1Error,
    OpenF1Live,
    OpenF1Session,
    Pacer,
    SessionSpec,
    get_records,
    recorded_session,
    resolve_session,
)
from pixelhub.providers.f1.recording import (
    MISSING_XY,
    SessionPayload,
    WireDriver,
    WireInterval,
    WireLap,
    WireLocation,
    WireMessage,
    WirePit,
    WirePosition,
    WireResult,
    WireSession,
    WireStint,
    build_recording,
    encode_gap,
    from_compact,
    resample_locations,
    to_compact,
)

ModelT = TypeVar("ModelT", bound=BaseModel)
FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
NOW = datetime(2026, 11, 29, 1, 0, tzinfo=UTC)
LV_SESSION = 11420


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def season_fixture() -> object:
    return parse_season(
        fixture("jolpica_schedule.json"),
        fixture("jolpica_driverstandings.json"),
        fixture("jolpica_constructorstandings.json"),
        fixture("jolpica_last_results.json"),
    )


# -- Jolpica -------------------------------------------------------------------------------


def test_jolpica_season_parses() -> None:
    season = parse_season(
        fixture("jolpica_schedule.json"),
        fixture("jolpica_driverstandings.json"),
        fixture("jolpica_constructorstandings.json"),
        fixture("jolpica_last_results.json"),
    )
    assert season.year == 2026
    assert len(season.races) == 23
    china = season.race(2)
    assert china is not None
    assert [s.name for s in china.sessions] == ["FP1", "SQ", "SPRINT", "QUALI", "RACE"]
    qatar = season.race(22)
    assert qatar is not None
    assert qatar.circuit_id == "losail"
    assert qatar.start == datetime(2026, 11, 29, 16, 0, tzinfo=UTC)
    assert season.standings_round == 22
    assert (season.drivers[0].code, season.drivers[0].points) == ("ANT", 402.0)
    assert season.constructors[0].constructor_id == "mercedes"
    assert season.last_result is not None
    winner = season.last_result.entries[0]
    assert (winner.code, winner.time, winner.points) == ("VER", "1:27:39.624", 25.0)
    assert season.next_race(NOW) is qatar


def test_simulated_season_always_has_a_next_weekend() -> None:
    for days in (0, 3, 40, 400):
        now = NOW + timedelta(days=days, hours=days)
        season = SimulatedSeason().sample(now)
        race = season.race(22)
        assert race is not None
        assert race.start is not None
        assert now < race.start + timedelta(hours=2)
        assert race.start - now < timedelta(days=8)


async def test_jolpica_requests() -> None:
    bodies = {
        "/ergast/f1/current.json": "jolpica_schedule.json",
        "/ergast/f1/current/driverstandings.json": "jolpica_driverstandings.json",
        "/ergast/f1/current/constructorstandings.json": "jolpica_constructorstandings.json",
        "/ergast/f1/current/last/results.json": "jolpica_last_results.json",
    }
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, text=fixture(bodies[request.url.path]))

    provider = JolpicaSeason()
    provider.pause = 0
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        season = await provider.fetch(client)
    assert seen == list(bodies)
    assert season.drivers[0].code == "ANT"


# -- OpenF1: a scripted API from the recorded responses ------------------------------------

ENDPOINT_FIXTURES = {
    "drivers": "openf1_drivers.json",
    "race_control": "openf1_race_control.json",
    "stints": "openf1_stints.json",
    "pit": "openf1_pit.json",
    "session_result": "openf1_session_result.json",
    "position": "openf1_position.json",
    "laps": "openf1_laps.json",
    "intervals": "openf1_intervals.json",
    "location": "openf1_location.json",
}


def openf1_api(
    seen: list[httpx.Request], token: str | None = None
) -> Callable[[httpx.Request], httpx.Response]:
    sessions = json.loads(fixture("openf1_sessions_race_2026.json"))

    def handler(request: httpx.Request) -> httpx.Response:  # noqa: PLR0911 - a router
        seen.append(request)
        if request.url == httpx.URL(TOKEN_URL):
            form = parse_qs(request.content.decode())
            if form == {"username": ["me@example.com"], "password": ["right"]}:
                body = {"access_token": "tok-1", "expires_in": "3600", "token_type": "bearer"}
                return httpx.Response(200, json=body)
            return httpx.Response(401, json={"detail": "Invalid credentials"})
        if token is not None and request.headers.get("Authorization") != f"Bearer {token}":
            return httpx.Response(401, json={"detail": "Not authenticated"})
        endpoint = request.url.path.removeprefix("/v1/")
        query = unquote(request.url.query.decode())
        if endpoint == "sessions":
            if "session_key=latest" in query or f"session_key={LV_SESSION}" in query:
                return httpx.Response(
                    200, json=[s for s in sessions if s["session_key"] == LV_SESSION]
                )
            if "year=2026" in query and "session_name=Race" in query:
                return httpx.Response(200, json=sessions)
            return httpx.Response(404, json={"detail": "No results found."})
        if endpoint == "meetings":
            return httpx.Response(200, json=[{"meeting_name": "Las Vegas Grand Prix"}])
        if endpoint in ENDPOINT_FIXTURES:
            return httpx.Response(200, text=fixture(ENDPOINT_FIXTURES[endpoint]))
        return httpx.Response(404, json={"detail": "No results found."})

    return handler


async def test_openf1_empty_result_is_an_empty_list() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "No results found."})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await get_records(client, "pit", WirePit, "session_key=1", pacer=Pacer(0)) == []


async def test_openf1_filters_are_sent_as_written() -> None:
    seen: list[httpx.Request] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(openf1_api(seen))) as client:
        await get_records(
            client,
            "intervals",
            WireInterval,
            "session_key=1&date>=2026-11-22T04:00:00&date<2026-11-22T04:30:00",
            pacer=Pacer(0),
        )
    query = unquote(seen[0].url.query.decode())
    assert query == "session_key=1&date>=2026-11-22T04:00:00&date<2026-11-22T04:30:00"


async def test_resolve_session_by_round_skips_cancelled_races() -> None:
    seen: list[httpx.Request] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(openf1_api(seen))) as client:
        # Rounds 4 and 5 (Bahrain, Jeddah) were cancelled: round 21 is Las Vegas.
        vegas = await resolve_session(client, SessionSpec(2026, 21), NOW, Pacer(0))
        latest = await resolve_session(client, SessionSpec(2026), NOW, Pacer(0))
        with pytest.raises(OpenF1Error, match="not finished"):
            await resolve_session(client, SessionSpec(2026, 22), NOW, Pacer(0))
        with pytest.raises(OpenF1Error, match="no round 30"):
            await resolve_session(client, SessionSpec(2026, 30), NOW, Pacer(0))
    assert vegas.session_key == LV_SESSION
    assert latest.session_key == LV_SESSION  # Qatar (round 22) has not finished at NOW


async def test_openf1_session_fetch_builds_a_recording() -> None:
    seen: list[httpx.Request] = []
    provider = OpenF1Session(SessionSpec(2026, 21), now=lambda: NOW)
    provider.pause = 0
    async with httpx.AsyncClient(transport=httpx.MockTransport(openf1_api(seen))) as client:
        rec = await provider.fetch(client)
    endpoints = [r.url.path.removeprefix("/v1/") for r in seen]
    assert endpoints.count("intervals") == 4  # 30-minute windows over ~93 minutes
    assert {"drivers", "position", "laps", "stints", "pit", "race_control"} <= set(endpoints)
    assert rec.session.meeting_name == "Las Vegas Grand Prix"
    assert rec.session.session_key == LV_SESSION
    assert rec.total_laps == 50
    assert len(rec.drivers) == 22
    assert rec.driver(3) is not None
    assert rec.driver(3).colour == (0x47, 0x81, 0xD7)  # type: ignore[union-attr]
    assert rec.start == 60.0  # playback opens a minute before SESSION STARTED
    assert provider.last_pacer is not None
    assert provider.last_pacer.requests == len(seen)


def test_gap_encoding() -> None:
    assert encode_gap(1.5) == 1.5
    assert encode_gap("+1 LAP") == -1.0
    assert encode_gap("+2 LAPS") == -2.0
    assert encode_gap(None) != encode_gap(None)  # NaN
    assert format_gap(0.639) == "+0.6"
    assert format_gap(101.0) == "+1:41"
    assert format_gap(-1.0) == "+1L"
    assert format_gap(None) is None


# -- live timing (paid; mocked) ------------------------------------------------------------


async def test_live_logs_in_and_sends_the_bearer_token() -> None:
    seen: list[httpx.Request] = []
    during = datetime(2026, 11, 22, 4, 30, tzinfo=UTC)  # mid-race at Las Vegas
    live = OpenF1Live("me@example.com", "right", now=lambda: during)
    live.pause = 0
    transport = httpx.MockTransport(openf1_api(seen, token="tok-1"))
    async with httpx.AsyncClient(transport=transport) as client:
        rec = await live.fetch(client)
        first = len(seen)
        await live.fetch(client)
    assert seen[0].method == "POST"
    assert seen[0].headers["content-type"] == "application/x-www-form-urlencoded"
    assert all(r.headers.get("Authorization") == "Bearer tok-1" for r in seen[1:])
    assert sum(r.url == httpx.URL(TOKEN_URL) for r in seen) == 1  # the token is reused
    assert rec.session.session_key == LV_SESSION
    second = [unquote(r.url.query.decode()) for r in seen[first:]]
    assert len(second) == 6  # the second poll asks only for what is new
    assert any("date>" in q for q in second if "position" in q or "session_key" in q)


async def test_live_rejected_login_is_reported_plainly() -> None:
    seen: list[httpx.Request] = []
    live = OpenF1Live("me@example.com", "wrong")
    async with httpx.AsyncClient(transport=httpx.MockTransport(openf1_api(seen))) as client:
        with pytest.raises(OpenF1AuthError, match="rejected"):
            await live.fetch(client)
    assert "wrong" not in str(live.params)  # credentials stay out of the key


async def test_live_without_live_access_is_an_auth_error() -> None:
    seen: list[httpx.Request] = []
    live = OpenF1Live("me@example.com", "right")
    live.pause = 0
    transport = httpx.MockTransport(openf1_api(seen, token="another-token"))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(OpenF1AuthError, match="401"):
            await live.fetch(client)


# -- the recording ------------------------------------------------------------------------


def lv_payload() -> SessionPayload:
    def load(name: str, model: type[ModelT]) -> list[ModelT]:
        return [model.model_validate(r) for r in json.loads(fixture(name))]

    [session] = [
        s
        for s in load("openf1_sessions_race_2026.json", WireSession)
        if s.session_key == LV_SESSION
    ]
    return SessionPayload(
        session=session,
        meeting_name="Las Vegas Grand Prix",
        drivers=load("openf1_drivers.json", WireDriver),
        positions=load("openf1_position.json", WirePosition),
        intervals=load("openf1_intervals.json", WireInterval),
        laps=load("openf1_laps.json", WireLap),
        stints=load("openf1_stints.json", WireStint),
        pits=load("openf1_pit.json", WirePit),
        messages=load("openf1_race_control.json", WireMessage),
        results=load("openf1_session_result.json", WireResult),
    )


def test_compact_round_trip() -> None:
    rec = build_recording(lv_payload())
    again, cars = from_compact(json.loads(json.dumps(to_compact(rec, None))))
    assert cars is None
    assert again.drivers == rec.drivers
    assert again.messages == rec.messages
    t = rec.start + 300
    assert moment(again, t).cars == moment(rec, t).cars


def test_locations_are_resampled_and_packed() -> None:
    samples = [WireLocation.model_validate(r) for r in json.loads(fixture("openf1_location.json"))]
    origin = samples[0].date
    packed = resample_locations(samples, origin, 0.0, 1.0, 40)
    assert set(packed) == {3}
    assert len(packed[3]) == 40 * 4
    bundled = recorded_session()[1]
    assert bundled is not None
    where = bundled.at(recorded_session()[0].start + 600)
    assert len(where) >= 18
    assert all(MISSING_XY not in xy for xy in where.values())


def test_bundled_session_is_the_las_vegas_race() -> None:
    rec, cars = recorded_session()
    assert rec.session.session_key == LV_SESSION
    assert rec.total_laps == 50
    assert cars is not None
    assert cars.step == 4.0
    assert (
        FIXTURES.parent.parent / "src/pixelhub/providers/f1/data/session_sim.json.gz"
    ).stat().st_size < 300_000


def test_track_status_follows_race_control() -> None:
    rec, _ = recorded_session()
    sc = rec.offset(datetime(2026, 11, 22, 4, 34, 26, tzinfo=UTC))
    finish = rec.offset(datetime(2026, 11, 22, 5, 31, 25, tzinfo=UTC))
    assert track_status(rec.messages, 10, rec.start) is TrackStatus.PRE
    assert track_status(rec.messages, rec.start + 400, rec.start) is TrackStatus.GREEN
    assert track_status(rec.messages, sc + 60, rec.start) is TrackStatus.SC
    assert track_status(rec.messages, sc + 1000, rec.start) is not TrackStatus.SC
    assert track_status(rec.messages, finish + 1, rec.start) is TrackStatus.FINISHED
    kinds = [kind for kind, _ in crossed(rec, 0, rec.end)]
    assert kinds == ["safety_car", "finish"]
    at_sc = moment(rec, sc + 2)
    assert at_sc.card is not None
    assert at_sc.lap == 19
    assert moment(rec, sc + 30).card is None
    end = moment(rec, rec.end)
    assert end.cars[0].code == "VER"
    assert end.lap == 50


# -- circuits ------------------------------------------------------------------------------


def test_rdp_keeps_corners_and_drops_straights() -> None:
    line = [(float(x), 0.0) for x in range(10)]
    assert rdp(line, 0.5) == [(0.0, 0.0), (9.0, 0.0)]
    corner = [*line, *[(9.0, float(y)) for y in range(1, 10)]]
    assert rdp(corner, 0.5) == [(0.0, 0.0), (9.0, 0.0), (9.0, 9.0)]
    wobble = [(0.0, 0.0), (5.0, 0.4), (10.0, 0.0)]
    assert rdp(wobble, 0.5) == [(0.0, 0.0), (10.0, 0.0)]
    assert rdp(wobble, 0.3) == wobble
    assert rdp([(1.0, 1.0)], 1.0) == [(1.0, 1.0)]


def test_transform_fits_the_longer_side_and_flips_y() -> None:
    t = Transform.fit([(-100.0, 50.0), (300.0, -50.0)])
    assert t.apply(-100, 50) == (0.0, 0.0)
    assert t.apply(300, -50) == (1000.0, 250.0)


def test_bundled_outlines_cover_the_season() -> None:
    season = SimulatedSeason().sample(NOW)
    missing = [r.circuit_id for r in season.races if outline_for(r.circuit_id) is None]
    assert missing == []
    for outline in outlines().values():
        assert 15 <= len(outline.points) <= 120
        s2, s3 = outline.sectors
        assert 0 < s2 < s3 < len(outline.points)
    vegas = outline_for(circuit_key=152)
    assert vegas is not None
    assert vegas.circuit_id == "vegas"
