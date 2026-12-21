"""Forza Motorsport Dash fixtures and a real IPv4 loopback handoff to the runner."""

from __future__ import annotations

import select
import socket
import struct
from pathlib import Path

import pytest

from pixelhub_bridge import cli, discovery
from pixelhub_bridge.config import BridgeConfig
from pixelhub_bridge.runner import Runner
from pixelhub_bridge.sources import forza
from pixelhub_bridge.sources.forza import ForzaSource, decode_dash
from tests.test_protocol import validator


def packet(*, racing: int = 1, stamp: int = 70, rpm: float = 5_710.0) -> bytes:
    data = bytearray(331)
    struct.pack_into("<iIfff", data, 0, racing, stamp, 8500.0, 1000.0, rpm)
    struct.pack_into("<f", data, 244, 71.25)
    struct.pack_into("<ffff", data, 284, 95.5, 96.75, 24.5, 210.0)
    struct.pack_into("<H6B", data, 300, 4, 2, 255, 51, 7, 8, 5)
    return bytes(data)


def test_documented_dash_offsets_and_raw_lap_gear() -> None:
    frame = decode_dash(packet())
    assert frame and frame.timestamp == 70
    assert frame.telemetry == {
        "speed_mps": 71.25,
        "rpm": 5710.0,
        "max_rpm": 8500.0,
        "gear": 5,
        "lap": 4,
        "position": 2,
        "throttle": 1,
        "brake": 0.2,
        "lap_best_s": 95.5,
        "lap_last_s": 96.75,
        "lap_current_s": 24.5,
    }
    menu = decode_dash(packet(racing=0))
    assert menu and menu.telemetry is None


def test_missing_times_position_and_limit_do_not_turn_into_facts() -> None:
    raw = bytearray(packet())
    struct.pack_into("<f", raw, 8, 0.0)
    struct.pack_into("<fff", raw, 284, 0.0, -1.0, 0.0)
    raw[302] = 0
    raw[307] = 0
    message = decode_dash(bytes(raw))
    assert message and message.telemetry
    data = message.telemetry
    assert data["lap_best_s"] is None and data["lap_last_s"] is None
    assert data["position"] is None and data["max_rpm"] is None
    assert data["gear"] == 0 and data["lap_current_s"] == 0.0


@pytest.mark.parametrize(
    "raw", [b"", packet()[:232], packet()[:311], packet() + b"x", packet(racing=2)]
)
def test_invalid_packet_lengths_and_flags(raw: bytes) -> None:
    assert decode_dash(raw) is None


@pytest.mark.parametrize(
    ("offset", "value"),
    [(16, float("nan")), (244, float("inf")), (244, -1.0), (16, 50001.0), (244, 251.0)],
)
def test_malformed_core_reading_is_dropped(offset: int, value: float) -> None:
    raw = bytearray(packet())
    struct.pack_into("<f", raw, offset, value)
    assert decode_dash(bytes(raw)) is None


def test_setup_is_opt_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "test.json"
    cfg = BridgeConfig(server_url="http://localhost:8080", token="phsb1_" + "x" * 32)
    assert [source.sim for source in cli.sources_for(cfg)] == ["iracing", "msfs"]
    cfg.save(path)
    monkeypatch.setattr(discovery, "available", lambda: False)
    monkeypatch.setattr(cli, "server_info", lambda _: {"version": "test"})
    replies = iter(["", "", "forza"])
    monkeypatch.setattr("builtins.input", lambda _: next(replies))
    assert cli.main(["--config", str(path), "setup"]) == 0
    sources = cli.sources_for(BridgeConfig.load(path))
    assert len(sources) == 1 and isinstance(sources[0], ForzaSource)
    assert sources[0].address == ("127.0.0.1", 5300)


def test_no_stream_or_busy_port_never_announces_a_connection() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as held:
        held.bind(("127.0.0.1", 0))
        source = ForzaSource(port=held.getsockname()[1])
        assert not source.open()
    assert not source.open()
    source.close()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as replacement:
        replacement.bind(source.address)


@pytest.mark.parametrize("menu", [False, True])
def test_real_loopback_status_latest_frame_disconnect_and_release(
    menu: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = ForzaSource(port=0)
    runner = Runner([source])
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        wait = select.select

        # Deliver the first datagram after bind, with no racing thread or reserved port.
        def start(
            readers: list[socket.socket],
            writers: list[socket.socket],
            errors: list[socket.socket],
            timeout: float,
        ) -> tuple[list[socket.socket], list[socket.socket], list[socket.socket]]:
            sender.sendto(packet(), readers[0].getsockname())
            return wait(readers, writers, errors, timeout)

        monkeypatch.setattr(select, "select", start)
        try:
            first = runner.step(100.0)
            assert [m["kind"] for m in first] == ["status", "telemetry"]
            assert first[0]["data"]["connected"] is True
            assert first[0]["data"]["sim_version"] == "Forza Motorsport (2023)"
            stream = source._stream
            assert stream is not None
            address = stream.getsockname()

            def send(raw: bytes) -> None:
                sender.sendto(raw, address)
                assert wait([stream], [], [], 1)[0]

            send(packet(stamp=72, rpm=4321.0))
            latest = runner.step(100.2)
            assert len(latest) == 1 and latest[0]["data"]["rpm"] == 4321.0
            send(packet(stamp=73) + b"truncated")
            assert runner.step(100.4) == []
            send(packet(stamp=72))
            assert runner.step(101.0) == []
            if menu:
                send(packet(stamp=73, racing=0))
            lost = runner.step(101.1 if menu else 102.5)
            assert len(lost) == 1 and lost[0]["data"]["connected"] is False
            assert runner.attached is None
            for envelope in first + latest + lost:
                assert envelope["sim"] == "forza"
                validator().validate(envelope)
        finally:
            runner.close()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as replacement:
        replacement.bind(address)


def test_flood_read_is_bounded() -> None:
    class Flood:
        count = 0

        def recvfrom(self, size: int) -> tuple[bytes, tuple[str, int]]:
            self.count += 1
            assert size > 331
            return packet(stamp=self.count), ("127.0.0.1", 5000)

    stream = Flood()
    latest = forza.drain(stream)
    assert latest and latest.timestamp == stream.count == forza.MAX_DRAIN
