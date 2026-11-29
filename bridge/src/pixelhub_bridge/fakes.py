"""Pure-Python stand-ins for the iRacing SDK and SimConnect, fed by ``synth``.

They implement exactly the surfaces the adapters use (``IrsdkLike`` and
``SimConnectApi``), so replay mode and the tests run the real adapters, the
normalisers, the throttle and the transport on any OS. ``clock`` returns the
replay time in seconds; past the end of the recording the sim is "closed".
"""

from __future__ import annotations

import struct
from collections import deque
from collections.abc import Callable
from typing import Any

from pixelhub_bridge.sources import simconnect as sc
from pixelhub_bridge.sources.msfs import DEFINITIONS, FAST, MAIN, TEXT
from pixelhub_bridge.synth import RaceStint, ShortHop

Clock = Callable[[], float]


class FakeIrsdk:
    """``irsdk.IRSDK`` over a ``RaceStint``."""

    def __init__(self, race: RaceStint, clock: Clock, start_at: float = 0.0) -> None:
        self.race = race
        self.clock = clock
        self.start_at = start_at
        self.is_initialized = False
        self.frozen: Any = None
        self.startups = 0
        self.freezes = 0

    @property
    def running(self) -> bool:
        t = self.clock()
        return t >= self.start_at and self.race.running(t)

    @property
    def is_connected(self) -> bool:
        return self.is_initialized and self.running

    @property
    def session_info_update(self) -> int:
        frame = self.frozen or self.race.frame(self.clock())
        return int(frame.session_update)

    def startup(self) -> bool:
        self.startups += 1
        self.is_initialized = self.running
        return self.is_initialized

    def shutdown(self) -> None:
        self.is_initialized = False

    def freeze_var_buffer_latest(self) -> None:
        self.freezes += 1
        self.frozen = self.race.frame(self.clock())

    def unfreeze_var_buffer_latest(self) -> None:
        self.frozen = None

    def __getitem__(self, key: str) -> Any:  # noqa: ANN401
        frame = self.frozen or self.race.frame(self.clock())
        if key in frame.vars:
            return frame.vars[key]
        return frame.session.get(key)


class FakeSimConnect:
    """``SimConnectApi`` over a ``ShortHop``: packs data exactly as SimConnect does
    (``SIMCONNECT_RECV_SIMOBJECT_DATA`` with the values in definition order)."""

    def __init__(self, flight: ShortHop, clock: Clock, start_at: float = 0.0) -> None:
        self.flight = flight
        self.clock = clock
        self.start_at = start_at
        self.definitions: dict[int, list[tuple[str, str, int]]] = {}
        self.requests: dict[int, tuple[int, int, int]] = {}
        self.events: dict[int, str] = {}
        self.opened = False
        self._queue: deque[tuple[int, bytes]] = deque()
        self._text_sent_at = -1e9
        self._last_main: bytes | None = None
        self._filled_at: float | None = None

    def _running(self) -> bool:
        t = self.clock()
        return t >= self.start_at and self.flight.running(t)

    def open(self, name: str) -> None:
        del name
        if not self._running():
            raise OSError("no simulator")
        self.opened = True
        raw = bytearray(sc.RECV_HEADER.pack(284, 6, sc.RECV_OPEN))
        raw += b"KittyHawk".ljust(256, b"\0")
        raw += struct.pack("<IIII", 11, 0, 282174, 999)
        self._queue.append((sc.RECV_OPEN, bytes(raw)))

    def add_to_data_definition(self, define_id: int, datum: str, units: str, datatype: int) -> None:
        self.definitions.setdefault(define_id, []).append((datum, units, datatype))

    def request_data_on_sim_object(
        self, request_id: int, define_id: int, period: int, flags: int = 0, interval: int = 0
    ) -> None:
        self.requests[request_id] = (define_id, period, flags)
        del interval

    def subscribe_to_system_event(self, event_id: int, name: str) -> None:
        self.events[event_id] = name

    def close(self) -> None:
        self.opened = False

    def _data(self, define_id: int, values: dict[str, Any]) -> bytes:
        datums = DEFINITIONS[define_id]
        assert [d.name for d in datums] == [n for n, _, _ in self.definitions[define_id]]  # noqa: S101
        payload = sc.encode(values, datums)
        size = sc.DATA_OFFSET + len(payload)
        header = sc.RECV_HEADER.pack(size, 6, sc.RECV_SIMOBJECT_DATA)
        body = sc.SIMOBJECT_HEADER.pack(define_id, 0, define_id, 0, 1, 1, len(datums))
        return header + body + payload

    def get_next_dispatch(self) -> tuple[int, bytes] | None:
        if self.opened and not self._queue and self.clock() != self._filled_at:
            self._filled_at = self.clock()  # one simulation frame's worth per tick
            self._fill()
        return self._queue.popleft() if self._queue else None

    def _fill(self) -> None:
        t = self.clock()
        if not self._running():
            self._queue.append((sc.RECV_QUIT, sc.RECV_HEADER.pack(12, 6, sc.RECV_QUIT)))
            self.opened = False
            return
        values = self.flight.simvars(t)
        fast = dict(values, vs_fpm=values["fast_vs_fpm"])
        self._queue.append((sc.RECV_SIMOBJECT_DATA, self._data(FAST, fast)))
        main = self._data(MAIN, values)
        if main != self._last_main:  # SIMCONNECT_DATA_REQUEST_FLAG_CHANGED
            self._last_main = main
            self._queue.append((sc.RECV_SIMOBJECT_DATA, main))
        if t - self._text_sent_at >= 1.0:
            self._text_sent_at = t
            text = dict(values, **ShortHop.TEXT)
            self._queue.append((sc.RECV_SIMOBJECT_DATA, self._data(TEXT, text)))
