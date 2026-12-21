"""APRS: the packet parser (APRS 1.0.1 examples), KISS/AX.25 decoding, the receive-only
APRS-IS and KISS clients (fake sockets), the station log, events, and every screen.

``fixtures/aprs_spec_examples.txt`` holds the specification's own examples plus a
few hand-built lines: APRS-IS could not be reached from the build environment, so
there is no live capture (see the file header).
"""

from __future__ import annotations

import asyncio
import dataclasses
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from pixelhub.apps.aprs import AprsApp, AprsConfig
from pixelhub.apps.aprs_screens import build_view
from pixelhub.apps.radio_common import Glyph, aprs_glyph, watch_matches
from pixelhub.providers.aprs import (
    AprsIsFeed,
    KissTncFeed,
    SimulatedAprs,
    build_filter,
    login_line,
    read_lines,
)
from pixelhub.providers.aprs_log import AprsLog, AprsState
from pixelhub.providers.aprs_packet import AprsParseError, parse_line, path_summary
from pixelhub.providers.ax25 import KissDecoder, encode_address, kiss_frame, ui_frame_to_tnc2
from pixelhub.sdk import AppEvent, Location, Preferences, RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden
from tests.radio_helpers import assert_paper

FIXTURES = Path(__file__).resolve().parent / "fixtures"
NOW = datetime(2026, 11, 29, 12, 0, 3, tzinfo=UTC)
HOME = Preferences(location=Location("Home", 51.5, -0.12))
SIZES = ((128, 64), (64, 32))
SCREENS = ("stations", "messages", "weather", "tracker", "map")


def lines() -> list[str]:
    text = (FIXTURES / "aprs_spec_examples.txt").read_text(encoding="utf-8")
    return [line for line in text.splitlines() if line and not line.startswith("#")]


# -- parser -------------------------------------------------------------------------------


def test_every_fixture_line_parses_to_a_known_kind() -> None:
    kinds = [parse_line(line).kind for line in lines()]
    assert "other" not in kinds
    assert set(kinds) >= {"mic-e", "position", "weather", "object", "item", "message", "status"}


def test_mic_e_worked_example_from_the_spec() -> None:
    packet = parse_line(lines()[0])
    assert packet.kind == "mic-e"
    pos = packet.position
    assert pos is not None
    assert pos.latitude == pytest.approx(33 + 25.64 / 60, abs=1e-6)
    assert pos.longitude == pytest.approx(-(112 + 7.74 / 60), abs=1e-6)
    assert (pos.course, pos.speed_kmh, pos.symbol_table, pos.symbol) == (251, 0.0, "/", "j")
    assert packet.mice_message == "Returning"
    # The plain report of the same moment agrees to a hundredth of a minute.
    plain = parse_line(lines()[1]).position
    assert plain is not None
    assert plain.latitude == pytest.approx(pos.latitude, abs=0.0002)
    assert plain.course == 251


def test_weather_reports_convert_to_metric() -> None:
    positioned, timed, positionless = (parse_line(line) for line in lines()[2:5])
    for packet in (positioned, timed, positionless):
        w = packet.weather
        assert packet.kind == "weather"
        assert w is not None
        assert w.wind_direction == 220
        assert w.wind_speed_ms == pytest.approx(4 * 0.44704)
        assert w.gust_ms == pytest.approx(5 * 0.44704)
        assert w.temperature_c == pytest.approx(25.0)
        assert w.humidity == 50
        assert w.pressure_hpa == pytest.approx(990.0)
        assert w.rain_1h_mm == 0.0
    assert positionless.position is None
    assert positioned.position is not None
    assert positioned.position.latitude == pytest.approx(49.058333, abs=1e-5)


def test_missing_weather_fields_stay_missing() -> None:
    packet = parse_line("N0CALL>APRS:!4903.50N/07201.75W_.../...g...t...h..b.....")
    w = packet.weather
    assert w is not None
    assert (w.wind_direction, w.wind_speed_ms, w.temperature_c, w.pressure_hpa) == (
        None,
        None,
        None,
        None,
    )


def test_objects_items_messages_status_telemetry() -> None:
    by_text = {line: parse_line(line) for line in lines()}
    obj = by_text["N0CALL>APRS:;LEADER   *092345z4903.50N/07201.75W>088/036"]
    assert (obj.kind, obj.subject, obj.killed) == ("object", "LEADER", False)
    assert obj.position is not None
    assert obj.position.course == 88
    assert obj.position.speed_kmh == pytest.approx(36 * 1.852)
    item = by_text["N0CALL>APRS:)AID #2!4903.50N/07201.75WA"]
    assert (item.kind, item.name) == ("item", "AID #2")
    msg = by_text["N0CALL>APRS::WU2Z     :Testing{003"].message
    assert msg is not None
    assert (msg.addressee, msg.text, msg.number, msg.kind) == ("WU2Z", "Testing", "003", "message")
    ack = by_text["N0CALL>APRS::WU2Z     :ack003"].message
    assert ack is not None
    assert (ack.kind, ack.number) == ("ack", "003")
    bln = by_text["N0CALL>APRS::BLN3     :Snow expected in Tampa RSN"].message
    ann = by_text["N0CALL>APRS::BLNQ     :Mt St Helen digi will be QRT this weekend"].message
    assert bln is not None
    assert ann is not None
    assert (bln.kind, ann.kind) == ("bulletin", "announcement")
    status = by_text["N0CALL>APRS:>092345zNet Control Center without a position"]
    assert status.status == "Net Control Center without a position"
    telemetry = by_text["N0CALL>APRS:T#005,199,000,255,073,123,01101001"]
    assert telemetry.telemetry == (199.0, 0.0, 255.0, 73.0, 123.0)


def test_path_summary_extensions_compressed_and_third_party() -> None:
    gated = parse_line(lines()[-3])
    assert path_summary(gated.path) == (("M0DIG-1",), "M0IGT-10", "qAR")
    assert gated.position is not None
    assert gated.position.altitude_m == pytest.approx(150 * 0.3048)
    assert gated.comment == "On the move"
    compressed = parse_line(lines()[-2]).position
    assert compressed is not None
    assert compressed.compressed
    assert compressed.latitude == pytest.approx(49.5, abs=1e-5)
    assert compressed.longitude == pytest.approx(-72.75, abs=1e-5)
    assert compressed.course is None  # "{" carries a radio range, not a course
    third = parse_line(lines()[-1])
    assert third.source == "M0ABC-5"
    assert third.path == ("TCPIP*", "qAC", "T2TEST")


def test_compressed_course_speed_and_altitude_from_the_spec() -> None:
    moving = parse_line("N0CALL>APRS:=/5L5L<+%A>7P[").position
    assert moving is not None
    assert moving.course == 88
    assert moving.speed_kmh == pytest.approx(36.2 * 1.852, rel=0.01)
    climbing = parse_line("N0CALL>APRS:=/5L5L<+%A>S]S").position
    assert climbing is not None
    assert climbing.altitude_m == pytest.approx(10004 * 0.3048, rel=0.001)


def test_ambiguity_and_bad_input() -> None:
    vague = parse_line("N0CALL>APRS:!49  .  N/072  .  W-").position
    assert vague is not None
    assert vague.ambiguity == 4
    assert parse_line("N0CALL>APRS:!9903.50N/07201.75W-").kind == "other"
    assert parse_line("N0CALL>APRS:zzzz").kind == "other"
    for bad in ("not a packet", "N0CALL>APRS:", "BAD CALL>APRS:!x", "A>B:" + "x" * 600):
        with pytest.raises(AprsParseError):
            parse_line(bad)


# -- KISS and AX.25 -----------------------------------------------------------------------


def ui_frame(info: bytes, digis: tuple[tuple[str, bool], ...] = ()) -> bytes:
    addresses = encode_address("APRS") + encode_address("M0ABC-9", last=not digis)
    for i, (call, repeated) in enumerate(digis):
        addresses += encode_address(call, last=i == len(digis) - 1, repeated=repeated)
    return addresses + bytes([0x03, 0xF0]) + info


def test_kiss_deframing_and_ax25_decode() -> None:
    frame = ui_frame(b"!5130.00N/00007.50W>Test \xc0\xdb", (("M0DIG-1", True), ("WIDE2-1", False)))
    stream = kiss_frame(frame) + kiss_frame(b"\x00", port=1)[:-1] + b"\xc0"
    decoder = KissDecoder()
    frames = decoder.feed(stream[:5]) + decoder.feed(stream[5:])
    assert frames == [frame, b"\x00"]
    text = ui_frame_to_tnc2(frames[0])
    assert text.startswith("M0ABC-9>APRS,M0DIG-1*,WIDE2-1:!5130.00N/00007.50W>Test ")
    assert parse_line(text).position is not None


def test_kiss_rejects_bad_frames() -> None:
    decoder = KissDecoder(max_frame=16)
    assert decoder.feed(b"\xc0\x00" + b"x" * 40 + b"\xc0") == []  # too long
    assert decoder.feed(b"\xc0\x00\xdb\x01abc\xc0") == []  # bad escape
    assert decoder.feed(b"\xc0\x01abc\xc0") == []  # not a data frame
    with pytest.raises(ValueError, match="UI frame"):
        ui_frame_to_tnc2(ui_frame(b"x")[:-3] + b"\x13\xf0x")
    with pytest.raises(ValueError, match="address"):
        ui_frame_to_tnc2(b"\x00" * 5)


# -- the receive-only clients -------------------------------------------------------------


class FakeWriter:
    def __init__(self) -> None:
        self.written: list[bytes] = []
        self.closed = False

    def write(self, data: bytes) -> None:
        self.written.append(data)

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        return None


@dataclass
class Sink:
    values: list[AprsState] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def value(self, value: AprsState, at: datetime | None = None) -> None:
        del at
        self.values.append(value)

    def ok(self) -> None:
        return None

    def fail(self, error: str) -> None:
        self.errors.append(error)


def test_login_line_and_filter() -> None:
    filt = build_filter(51.5, -0.12, 900, callsign="M0ABC-7", watch=("M0XYZ*",), extra="t/w")
    assert filt == "r/51.50/-0.12/300 g/M0ABC* b/M0XYZ* t/w"
    line = login_line("M0ABC-PH", filt)
    assert line.startswith("user M0ABC-PH pass -1 vers PixelHub ")
    assert line.endswith(" filter r/51.50/-0.12/300 g/M0ABC* b/M0XYZ* t/w\r\n")
    for bad in ("M0ABC-PHX", "M0", "M0ABC PH"):
        with pytest.raises(ValueError, match="login"):
            login_line(bad, "")
    with pytest.raises(ValueError, match="filter"):
        login_line("M0ABC-PH", "r/1/2/3\r\nuser x")


async def test_aprs_is_client_sends_only_the_login_line() -> None:
    reader = asyncio.StreamReader()
    writer = FakeWriter()
    reader.feed_data(b"# aprsc 2.1.19 29 Nov 2026 12:00:00 GMT T2TEST 1.2.3.4:14580\r\n")
    reader.feed_data(b"# logresp M0ABC-PH unverified, server T2TEST\r\n")
    for line in lines():
        reader.feed_data(line.encode("latin-1") + b"\r\n")
    reader.feed_data(b"x" * 700 + b"\r\n")  # over-long: dropped
    reader.feed_eof()

    async def opener(host: str, port: int) -> tuple[Any, Any]:
        assert (host, port) == ("rotate.aprs2.net", 14580)
        return reader, writer

    feed = AprsIsFeed(
        "M0ABC-PH", "r/51.50/-0.12/50 g/M0ABC*", latitude=51.5, longitude=-0.12, opener=opener
    )
    sink = Sink()
    with pytest.raises(ConnectionError, match="closed"):
        await feed.listen(sink)
    assert len(writer.written) == 1
    assert writer.written[0].startswith(b"user M0ABC-PH pass -1 vers PixelHub ")
    assert writer.closed
    state = feed.log.state(datetime.now(UTC))
    assert state.server == "T2TEST"
    assert state.verified is False
    assert state.packets == len(lines())
    assert sink.values  # the first snapshot is pushed at once


async def test_read_lines_times_out_when_the_server_goes_quiet() -> None:
    reader = asyncio.StreamReader()
    got: list[bytes | None] = []

    async def drain() -> None:
        got.extend([line async for line in read_lines(reader, idle_timeout=0.05, tick=0.01)])

    with pytest.raises(ConnectionError, match="no data"):
        await drain()
    assert got == []  # extend never ran: the generator raised first


async def test_kiss_client_reads_frames_and_never_writes() -> None:
    reader = asyncio.StreamReader()
    writer = FakeWriter()
    reader.feed_data(kiss_frame(ui_frame(b"!5130.00N/00007.50W>Mobile", (("M0DIG-1", True),))))
    reader.feed_data(kiss_frame(b"garbage"))
    reader.feed_eof()

    async def opener(host: str, port: int) -> tuple[Any, Any]:
        assert (host, port) == ("direwolf.lan", 8001)
        return reader, writer

    feed = KissTncFeed(
        "direwolf.lan",
        8001,
        local_network=True,
        owner="M0ABC",
        latitude=51.5,
        longitude=-0.12,
        opener=opener,
    )
    with pytest.raises(ConnectionError, match="TNC closed"):
        await feed.listen(Sink())
    assert writer.written == []
    [station] = feed.log.state(datetime.now(UTC)).stations
    assert (station.callsign, station.digis) == ("M0ABC-9", ("M0DIG-1",))
    assert feed.params == ("direwolf.lan", 8001, True)


def test_log_is_bounded_and_dedupes_message_retries() -> None:
    log = AprsLog(max_stations=3, max_messages=2)
    for i in range(6):
        log.add(parse_line(f"M0AA{i}>APRS:!5130.00N/00007.50W-"), NOW)
    for _ in range(3):
        log.add(parse_line("M0AA1>APRS::M0ABC    :hello{1"), NOW)
    state = log.state(NOW)
    assert [s.callsign for s in state.stations] == ["M0AA1", "M0AA5", "M0AA4"]
    assert len(state.messages) == 1
    assert state.per_minute[-1] == 9
    assert len(state.per_minute) == 60


def test_symbols_and_watch_patterns() -> None:
    assert aprs_glyph("/", ">") is Glyph.VEHICLE
    assert aprs_glyph("\\", "#") is Glyph.RELAY
    assert aprs_glyph("/", "_") is Glyph.WEATHER
    assert aprs_glyph("/", "Q") is Glyph.OBJECT
    assert watch_matches("M0XYZ*", "m0xyz-9")
    assert not watch_matches("M0XYZ", "M0XYZ-9")


# -- the app ------------------------------------------------------------------------------


@dataclass
class EventTester(AppTester):
    events: list[AppEvent] = field(default_factory=list)

    def context(self) -> Any:
        return dataclasses.replace(
            super().context(), _emit_event=self.events.append, app_id=self.app.manifest.id
        )


def sim(at: datetime = NOW) -> AprsState:
    return SimulatedAprs(51.5, -0.12, "M0ABC").sample(at)


def app(**config: Any) -> AprsApp:
    return AprsApp(AprsConfig(callsign="M0ABC", watch=["SIM1*"], **config))


async def render(
    aprs: AprsApp, data: object, size: tuple[int, int], *, prefs: Preferences = HOME
) -> Any:
    tester = AppTester(aprs, now=NOW, preferences=prefs, data={"aprs-is": data, "aprs-kiss": data})
    await tester.start()
    return tester.render(*size).image


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("screen", SCREENS)
async def test_screens(tmp_path: Path, screen: str, size: tuple[int, int]) -> None:
    data = snapshot(sim(), NOW - timedelta(seconds=3))
    image = await render(app(screens=[screen]), data, size)
    assert_golden(image, f"aprs_{screen}_{size[0]}x{size[1]}", tmp_path)


@pytest.mark.parametrize(
    "state", ["sim", "stale", "waiting", "error", "empty", "no_callsign", "no_tnc", "no_home"]
)
async def test_states(tmp_path: Path, state: str) -> None:
    aprs = app()
    data: object = snapshot(sim(), NOW - timedelta(seconds=3))
    prefs = HOME
    if state == "sim":
        data = snapshot(sim(), NOW, simulated=True)
    elif state == "stale":
        data = snapshot(sim(), NOW - timedelta(minutes=20), stale_after=timedelta(minutes=5))
    elif state == "waiting":
        data = None
    elif state == "error":
        data = ConnectionError("no data from the server for 90s")
    elif state == "empty":
        data = snapshot(AprsLog().state(NOW), NOW)
    elif state == "no_callsign":
        aprs = AprsApp(AprsConfig())
    elif state == "no_tnc":
        aprs = app(source="kiss")
    elif state == "no_home":
        aprs = app(screens=["map"])
        prefs = Preferences()
    image = await render(aprs, data, (128, 64), prefs=prefs)
    assert_golden(image, f"aprs_state_{state}_128x64", tmp_path)


async def test_subscription_and_kiss_source() -> None:
    tester = AppTester(app(), now=NOW, preferences=HOME, data={"aprs-is": sim()})
    await tester.start()
    feed = tester.subscriptions["aprs-is"].provider
    assert isinstance(feed, AprsIsFeed)
    assert feed.login == "M0ABC-PH"
    assert feed.server_filter == "r/51.50/-0.12/50 g/M0ABC* b/SIM1*"
    kiss = AppTester(app(source="kiss", kiss_host="Direwolf.LAN"), now=NOW, preferences=HOME)
    await kiss.start()
    assert isinstance(kiss.subscriptions["aprs-kiss"].provider, KissTncFeed)
    assert kiss.subscriptions["aprs-kiss"].provider.params == ("direwolf.lan", 8001, True)


async def test_events_message_new_station_and_watch() -> None:
    log = AprsLog()
    log.add(parse_line("SIM1-9>APRS,qAR,SIM3-10:!5130.00N/00007.50W>"), NOW - timedelta(hours=2))
    log.add(parse_line("M0OLD>APRS,qAR,SIM3-10:!5131.00N/00007.50W-"), NOW - timedelta(minutes=2))
    tester = EventTester(app(), now=NOW, preferences=HOME, data={"aprs-is": log.state(NOW)})
    await tester.start()
    assert tester.events == []  # the first look is a baseline
    log.add(parse_line("SIM2>APRS,qAR,SIM3-10::M0ABC-7  :See you at 8{5"), NOW)
    log.add(parse_line("SIM2>APRS,qAR,SIM3-10::M0ZZZ    :Not for you{6"), NOW)
    log.add(parse_line("M0NEW>APRS,qAR,SIM3-10:!5129.00N/00008.00W-Hello"), NOW)
    log.add(parse_line("SIM1-9>APRS,qAR,SIM3-10:!5130.10N/00007.50W>Back"), NOW)
    tester.subscriptions["aprs-is"].set(snapshot(log.state(NOW), NOW, simulated=True))
    await tester.app.update(UpdateContext(NOW, lambda: None, HOME))
    assert not tester.events
    tester.subscriptions["aprs-is"].set(snapshot(log.state(NOW), NOW))
    await tester.app.update(UpdateContext(NOW, lambda: None, HOME))
    by_kind = {e.kind: e for e in tester.events}
    assert sorted(by_kind) == ["aprs.message", "aprs.station_new", "aprs.watch_heard"]
    assert by_kind["aprs.message"].title == "APRS SIM2"
    assert by_kind["aprs.message"].detail == "See you at 8"
    assert by_kind["aprs.station_new"].title == "New APRS M0NEW"
    assert by_kind["aprs.watch_heard"].title == "Heard SIM1-9"
    tester.events.clear()
    await tester.app.update(UpdateContext(NOW, lambda: None, HOME))
    assert tester.events == []  # nothing new: nothing raised again


def test_view_filters_range_age_and_bulletins() -> None:
    config = AprsConfig(callsign="M0ABC", range_km=10, show_bulletins=False, max_age_min=5)
    view = build_view(sim(), config, HOME.location, NOW, "metric")
    assert all(r.fix is not None and r.fix.km <= 10 for r in view.stations)
    assert all(m.kind == "message" for m in view.messages)
    assert all(NOW - r.station.last_heard <= timedelta(minutes=5) for r in view.stations)


async def test_state_json() -> None:
    tester = AppTester(app(), now=NOW, preferences=HOME, data={"aprs-is": sim()})
    await tester.start()
    state = tester.app.state()
    assert state["receive_only"] is True
    assert state["stations"][0]["callsign"]
    assert {m["to"] for m in state["messages"]} <= {"M0ABC", "BLN1"}
    blank = AprsApp(AprsConfig()).state()
    assert blank["stations"] == []


def test_config_validation() -> None:
    assert AprsConfig(callsign=" m0abc-7 ").callsign == "M0ABC-7"
    assert AprsConfig(callsign="m0abc").login == "M0ABC-PH"
    with pytest.raises(ValueError, match="callsign"):
        AprsConfig(callsign="M0ABC-123")
    with pytest.raises(ValueError, match="not a callsign"):
        AprsConfig(watch=["bad call"])
    with pytest.raises(ValueError, match="extra_filter"):
        AprsConfig(extra_filter="r/1/2/3; rm")


@pytest.mark.parametrize(
    ("profile", "size"),
    [
        (RenderProfile.EINK, (792, 272)),
        (RenderProfile.EINK, (272, 792)),
        (RenderProfile.COLOUR, (800, 480)),
        (RenderProfile.COLOUR, (480, 800)),
    ],
    ids=lambda v: v.value if isinstance(v, RenderProfile) else f"{v[0]}x{v[1]}",
)
async def test_hires_pages(tmp_path: Path, profile: RenderProfile, size: tuple[int, int]) -> None:
    tester = AppTester(app(), now=NOW, preferences=HOME, data={"aprs-is": sim()})
    await tester.start()
    image = tester.render(*size, profile=profile).image
    if profile is RenderProfile.EINK:
        assert_paper(image)
    assert_golden(image, f"aprs_hires_{profile.value}_{size[0]}x{size[1]}", tmp_path)


async def test_hires_waiting_and_no_callsign(tmp_path: Path) -> None:
    for name, aprs, data in (
        ("waiting", app(), None),
        ("no_callsign", AprsApp(AprsConfig()), None),
    ):
        tester = AppTester(aprs, now=NOW, preferences=HOME, data={"aprs-is": data})
        await tester.start()
        image = tester.render(792, 272, profile=RenderProfile.EINK).image
        assert_paper(image)
        assert_golden(image, f"aprs_hires_{name}", tmp_path)
