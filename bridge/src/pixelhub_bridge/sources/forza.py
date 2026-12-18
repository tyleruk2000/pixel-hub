"""Forza Motorsport (2023) Dash UDP, directly or forwarded intact by SimHub.

The official Data Out Dash layout is packed little-endian on Windows. The
331-byte format ends in four tyre-wear floats and TrackOrdinal. Older games
and Sled packets are deliberately excluded. See docs/sim-bridge.md for setup.
"""

from __future__ import annotations

import logging
import select
import socket
import struct
from dataclasses import dataclass
from typing import Protocol

from pixelhub_bridge.protocol import Sample
from pixelhub_bridge.sources.base import SourceLostError

log = logging.getLogger(__name__)

HOST = "127.0.0.1"
PORT = 5300
SIZE = 331
MAX_DRAIN = 64
PROBE_SECONDS = 0.10  # six frames at the game's documented 60 Hz
STALE_SECONDS = 2.0


@dataclass(frozen=True, slots=True)
class Dash:
    timestamp: int
    telemetry: dict[str, float | int | None] | None  # None is an explicit menu packet


def decode_dash(raw: bytes) -> Dash | None:
    """Decode just the dashboard fields. Invalid packets never renew freshness."""
    if len(raw) != SIZE:
        return None
    racing, timestamp, maximum, _, rpm = struct.unpack_from("<iIfff", raw)
    if racing == 0:
        return Dash(timestamp, None)
    (speed,) = struct.unpack_from("<f", raw, 244)
    if racing != 1 or not (0 <= rpm <= 50_000 and 0 <= speed <= 250):
        return None
    best, last, current = struct.unpack_from("<fff", raw, 284)
    lap, position, throttle, brake, _, _, gear = struct.unpack_from("<H6B", raw, 300)
    # Preserve LapNumber and Gear as sent. No inferred index offset or reverse mapping.
    return Dash(
        timestamp,
        {
            "speed_mps": speed,
            "rpm": rpm,
            "max_rpm": maximum if 0 < maximum <= 50_000 else None,
            "gear": gear,
            "lap": lap,
            "position": position or None,
            "throttle": throttle / 255,
            "brake": brake / 255,
            "lap_best_s": best if 0 < best <= 86_400 else None,
            "lap_last_s": last if 0 < last <= 86_400 else None,
            "lap_current_s": current if 0 <= current <= 86_400 else None,
        },
    )


class _Receiver(Protocol):
    def recvfrom(self, size: int, /) -> tuple[bytes, tuple[str, int]]: ...


def drain(stream: _Receiver) -> Dash | None:
    """Bound work even under continuous input. Never truncate a larger packet to Dash."""
    latest = None
    for _ in range(MAX_DRAIN):
        try:
            raw, address = stream.recvfrom(65_535)
        except BlockingIOError:
            break
        if address[0] == HOST and (frame := decode_dash(raw)) is not None:
            latest = frame
    return latest


class ForzaSource:
    sim = "forza"
    poll_interval = 1 / 60

    def __init__(self, *, port: int = PORT) -> None:
        self.address = (HOST, port)
        self._stream: socket.socket | None = None
        self._pending: Dash | None = None
        self._last_stamp: int | None = None
        self._last_at: float | None = None

    def available(self) -> tuple[bool, str]:
        return True, f"Forza Motorsport Dash UDP on {HOST}:{self.address[1]}"

    def version(self) -> str:
        return "Forza Motorsport (2023)"

    def open(self) -> bool:
        # Binding alone is not a connection. Sample the current stream briefly on each
        # runner probe. No listener, stale queue or attachment survives an idle probe.
        self.close()
        try:
            stream = self._stream = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            stream.bind(self.address)
            stream.setblocking(False)
            if select.select([stream], [], [], PROBE_SECONDS)[0]:
                frame = drain(stream)
                if frame is not None and frame.telemetry is not None:
                    self._pending = frame
                    return True
        except OSError as exc:
            log.warning("Forza Motorsport listener at %s failed: %s", self.address, exc)
        self.close()
        return False

    def read(self, now: float) -> list[Sample]:
        if self._stream is None:
            raise SourceLostError("Forza Motorsport listener closed")
        if self._last_at is not None and (
            now < self._last_at or now - self._last_at >= STALE_SECONDS
        ):
            raise SourceLostError("Forza Motorsport telemetry stopped")
        try:
            frame = drain(self._stream) or self._pending
        except OSError as exc:
            raise SourceLostError("Forza Motorsport listener failed") from exc
        self._pending = None
        if frame is None:
            return []
        if frame.telemetry is None:
            raise SourceLostError("Forza Motorsport race stopped")
        # TimestampMS is a wrapping uint32. Repeated frames do not renew a session.
        if frame.timestamp == self._last_stamp:
            return []
        self._last_stamp = frame.timestamp
        self._last_at = now
        return [Sample(self.sim, "telemetry", frame.telemetry, now)]

    def close(self) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None
        self._pending = None
        self._last_stamp = None
        self._last_at = None
