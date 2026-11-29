"""A compact, immutable recording of one F1 session, from OpenF1 data.

The same model holds a historical session fetched from OpenF1, the live session
polled with a paid OpenF1 account and the bundled simulated session. Times are
seconds after ``origin`` (floats), which keeps a whole race in a few megabytes
of Python objects (see docs/data-sources.md for measured sizes).

``parse_*`` functions turn OpenF1 JSON records into the model; ``to_compact`` /
``from_compact`` serialise it for the bundled simulation file.
"""

from __future__ import annotations

import bisect
import math
from array import array
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

LAPPED = -1.0
"""A gap of -n means n laps behind (OpenF1 reports ``"+1 LAP"``)."""


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


# -- the model -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SessionInfo:
    session_key: int
    session_name: str
    """``Race``, ``Sprint``, ``Qualifying`` ..."""
    meeting_name: str
    circuit_key: int | None
    circuit_name: str
    country_code: str
    year: int
    date_start: datetime
    date_end: datetime


@dataclass(frozen=True, slots=True)
class Driver:
    number: int
    code: str
    """Three-letter acronym, e.g. ``VER``."""
    name: str
    team: str
    colour: tuple[int, int, int] | None
    """OpenF1 ``team_colour``."""


@dataclass(frozen=True, slots=True)
class Series:
    """Values of one driver over time, sorted by time."""

    times: tuple[float, ...]
    values: tuple[float, ...]

    def at(self, t: float) -> float | None:
        """The latest value at or before ``t``."""
        i = bisect.bisect_right(self.times, t) - 1
        return self.values[i] if i >= 0 else None

    def changed(self, t: float, window: float) -> float | None:
        """The value ``window`` seconds before ``t`` (for change arrows)."""
        return self.at(t - window)


@dataclass(frozen=True, slots=True)
class DriverTiming:
    number: int
    position: Series
    gap: Series
    """Gap to the leader, seconds; ``-n`` for n laps behind; NaN unknown."""
    interval: Series
    """Gap to the car ahead, same encoding."""
    lap_starts: tuple[float, ...]
    """When each lap started (index 0 = lap 1)."""


@dataclass(frozen=True, slots=True)
class Stint:
    driver: int
    lap_start: int
    lap_end: int | None
    compound: str | None
    tyre_age_at_start: int


@dataclass(frozen=True, slots=True)
class PitStop:
    t: float
    """Pit lane entry."""
    driver: int
    lap: int | None
    lane_s: float | None
    stop_s: float | None


@dataclass(frozen=True, slots=True)
class Message:
    t: float
    lap: int | None
    category: str
    """``Flag``, ``SafetyCar``, ``SessionStatus``, ``Other`` ..."""
    flag: str | None
    scope: str | None
    sector: int | None
    text: str


@dataclass(frozen=True, slots=True)
class ResultRow:
    position: int | None
    driver: int
    laps: int | None
    status: str
    """``""`` for a classified finisher, else ``DNF``, ``DNS`` or ``DSQ``."""
    gap: str | None
    """``+12.345`` or ``+1 LAP`` as OpenF1 gives it; None for the winner."""


@dataclass(frozen=True, slots=True)
class Recording:
    """Everything needed to replay a session's timing."""

    session: SessionInfo
    origin: datetime
    """Time zero for every ``t`` in the recording."""
    start: float
    """When the session started (``SESSION STARTED``), seconds after ``origin``."""
    end: float
    """When playback ends (a little after the chequered flag or the last data)."""
    drivers: tuple[Driver, ...]
    timing: tuple[DriverTiming, ...]
    stints: tuple[Stint, ...]
    pits: tuple[PitStop, ...]
    messages: tuple[Message, ...]
    result: tuple[ResultRow, ...]
    total_laps: int | None

    def offset(self, at: datetime) -> float:
        return (at - self.origin).total_seconds()

    def time(self, t: float) -> datetime:
        return self.origin + timedelta(seconds=t)

    def driver(self, number: int) -> Driver | None:
        return next((d for d in self.drivers if d.number == number), None)


@dataclass(frozen=True, slots=True)
class CarPositions:
    """Car locations resampled onto a regular grid, packed as signed 16-bit x, y pairs.

    ``points[number]`` holds ``2 * n`` values for samples at ``t0 + i * step``;
    a missing sample is ``MISSING_XY``. Raw OpenF1 coordinates (arbitrary origin,
    about decimetres) fit in 16 bits.
    """

    session_key: int
    origin: datetime
    t0: float
    step: float
    points: tuple[tuple[int, bytes], ...]

    def at(self, t: float) -> dict[int, tuple[int, int]]:
        i = round((t - self.t0) / self.step)
        out: dict[int, tuple[int, int]] = {}
        for number, packed in self.points:
            values = array("h")
            values.frombytes(packed[i * 4 : i * 4 + 4] if i >= 0 else b"")
            if len(values) == 2 and values[0] != MISSING_XY:  # noqa: PLR2004
                out[number] = (values[0], values[1])
        return out


MISSING_XY = -32768


# -- OpenF1 wire format --------------------------------------------------------------------


class _Wire(BaseModel):
    model_config = ConfigDict(extra="ignore")


class WireSession(_Wire):
    session_key: int
    session_name: str
    meeting_key: int
    circuit_key: int | None = None
    circuit_short_name: str = ""
    country_code: str | None = None
    year: int
    date_start: datetime
    date_end: datetime
    is_cancelled: bool = False

    @field_validator("date_start", "date_end")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return _aware(value)


class WireDriver(_Wire):
    driver_number: int
    name_acronym: str | None = None
    full_name: str | None = None
    team_name: str | None = None
    team_colour: str | None = None


class _Timed(_Wire):
    date: datetime
    driver_number: int

    @field_validator("date")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return _aware(value)


class WirePosition(_Timed):
    position: int


class WireInterval(_Timed):
    gap_to_leader: float | str | None = None
    interval: float | str | None = None


class WireLocation(_Timed):
    x: int
    y: int


class WireLap(_Wire):
    driver_number: int
    lap_number: int
    date_start: datetime | None = None
    lap_duration: float | None = None
    duration_sector_1: float | None = None
    duration_sector_2: float | None = None
    duration_sector_3: float | None = None

    @field_validator("date_start")
    @classmethod
    def _utc(cls, value: datetime | None) -> datetime | None:
        return _aware(value) if value is not None else None


class WireStint(_Wire):
    driver_number: int
    lap_start: int | None = None
    lap_end: int | None = None
    compound: str | None = None
    tyre_age_at_start: int | None = None


class WirePit(_Timed):
    lap_number: int | None = None
    lane_duration: float | None = None
    stop_duration: float | None = None


class WireMessage(_Wire):
    date: datetime
    lap_number: int | None = None
    category: str = "Other"
    flag: str | None = None
    scope: str | None = None
    sector: int | None = None
    message: str = ""

    @field_validator("date")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return _aware(value)


class WireResult(_Wire):
    position: int | None = None
    driver_number: int
    number_of_laps: int | None = None
    dnf: bool = False
    dns: bool = False
    dsq: bool = False
    gap_to_leader: float | str | None = None


@dataclass(frozen=True, slots=True)
class SessionPayload:
    """The OpenF1 records one session's recording is built from."""

    session: WireSession
    meeting_name: str
    drivers: Sequence[WireDriver]
    positions: Sequence[WirePosition]
    intervals: Sequence[WireInterval]
    laps: Sequence[WireLap]
    stints: Sequence[WireStint]
    pits: Sequence[WirePit]
    messages: Sequence[WireMessage]
    results: Sequence[WireResult]


# -- building ------------------------------------------------------------------------------

PRE_START = 60.0
"""Playback begins this long before the session start."""
POST_FINISH = 90.0
"""...and ends this long after the chequered flag."""


def parse_colour(hex_colour: str | None) -> tuple[int, int, int] | None:
    text = (hex_colour or "").strip().lstrip("#")
    if len(text) != 6:  # noqa: PLR2004
        return None
    try:
        value = int(text, 16)
    except ValueError:
        return None
    return (value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF


def encode_gap(value: float | str | None) -> float:
    """Seconds as a float, ``+n LAP(S)`` as ``-n``, anything else NaN."""
    if value is None:
        return float("nan")
    if isinstance(value, int | float):
        return float(value)
    text = value.strip().upper()
    if "LAP" in text:
        digits = "".join(ch for ch in text if ch.isdigit())
        return -float(digits or 1)
    try:
        return float(text.lstrip("+"))
    except ValueError:
        return float("nan")


def session_window(
    session: WireSession, messages: Sequence[WireMessage]
) -> tuple[datetime, datetime, datetime]:
    """``(origin, start, end)``: playback runs from a minute before the start to just
    after the chequered flag (or the scheduled end without one)."""
    started = next(
        (m.date for m in messages if m.category == "SessionStatus" and "STARTED" in m.message),
        session.date_start,
    )
    finished = next(
        (m.date for m in messages if m.flag == "CHEQUERED"),
        session.date_end,
    )
    origin = started - timedelta(seconds=PRE_START)
    return origin, started, max(finished, started) + timedelta(seconds=POST_FINISH)


def _series(points: Iterable[tuple[float, float]]) -> Series:
    ordered = sorted(points, key=lambda p: p[0])
    return Series(tuple(p[0] for p in ordered), tuple(p[1] for p in ordered))


def build_recording(payload: SessionPayload) -> Recording:
    """Turn raw OpenF1 records into a ``Recording`` (data before ``origin`` is dropped)."""
    session = payload.session
    messages = sorted(payload.messages, key=lambda m: m.date)
    origin, started, end = session_window(session, messages)

    def off(at: datetime) -> float:
        return round((at - origin).total_seconds(), 1)

    drivers = tuple(
        Driver(
            number=d.driver_number,
            code=(d.name_acronym or str(d.driver_number))[:3].upper(),
            name=d.full_name or "",
            team=d.team_name or "",
            colour=parse_colour(d.team_colour),
        )
        for d in sorted(payload.drivers, key=lambda d: d.driver_number)
    )
    numbers = [d.number for d in drivers]
    positions: dict[int, list[tuple[float, float]]] = {n: [] for n in numbers}
    # Keep the grid order from before the origin as the first sample.
    for p in sorted(payload.positions, key=lambda p: p.date):
        positions.setdefault(p.driver_number, []).append((max(0.0, off(p.date)), p.position))
    gaps: dict[int, list[tuple[float, float]]] = {n: [] for n in numbers}
    intervals: dict[int, list[tuple[float, float]]] = {n: [] for n in numbers}
    for i in payload.intervals:
        t = off(i.date)
        if t < 0:
            continue
        gaps.setdefault(i.driver_number, []).append((t, encode_gap(i.gap_to_leader)))
        intervals.setdefault(i.driver_number, []).append((t, encode_gap(i.interval)))
    lap_starts: dict[int, dict[int, float]] = {n: {} for n in numbers}
    for lap in payload.laps:
        start = off(lap.date_start) if lap.date_start is not None else None
        if start is None and lap.lap_number == 1:
            start = off(started)
        if start is not None:
            lap_starts.setdefault(lap.driver_number, {})[lap.lap_number] = start
    timing = tuple(
        DriverTiming(
            number=n,
            position=_series(positions.get(n, [])),
            gap=_series(gaps.get(n, [])),
            interval=_series(intervals.get(n, [])),
            lap_starts=_lap_starts(lap_starts.get(n, {})),
        )
        for n in sorted(set(numbers) | set(positions))
    )
    results = []
    for r in sorted(payload.results, key=lambda r: (r.position is None, r.position or 0)):
        status = "DSQ" if r.dsq else "DNS" if r.dns else "DNF" if r.dnf else ""
        gap = r.gap_to_leader
        gap_text = (
            None if gap in (None, 0) else (f"+{gap:.3f}" if isinstance(gap, float) else str(gap))
        )
        results.append(ResultRow(r.position, r.driver_number, r.number_of_laps, status, gap_text))
    laps_done = [r.number_of_laps for r in payload.results if r.number_of_laps]
    return Recording(
        session=SessionInfo(
            session_key=session.session_key,
            session_name=session.session_name,
            meeting_name=payload.meeting_name,
            circuit_key=session.circuit_key,
            circuit_name=session.circuit_short_name,
            country_code=session.country_code or "",
            year=session.year,
            date_start=session.date_start,
            date_end=session.date_end,
        ),
        origin=origin,
        start=off(started),
        end=off(end),
        drivers=drivers,
        timing=timing,
        stints=tuple(
            Stint(
                s.driver_number,
                s.lap_start or 1,
                s.lap_end,
                s.compound.upper() if s.compound else None,
                s.tyre_age_at_start or 0,
            )
            for s in sorted(payload.stints, key=lambda s: (s.driver_number, s.lap_start or 0))
        ),
        pits=tuple(
            PitStop(off(p.date), p.driver_number, p.lap_number, p.lane_duration, p.stop_duration)
            for p in sorted(payload.pits, key=lambda p: p.date)
        ),
        messages=tuple(
            Message(off(m.date), m.lap_number, m.category, m.flag, m.scope, m.sector, m.message)
            for m in messages
            if m.date >= origin
        ),
        result=tuple(results),
        total_laps=max(laps_done) if laps_done else None,
    )


def _lap_starts(starts: Mapping[int, float]) -> tuple[float, ...]:
    """Lap start times for laps 1..n, stopping at the first unknown lap."""
    out: list[float] = []
    for lap in range(1, (max(starts) if starts else 0) + 1):
        if lap not in starts:
            break
        out.append(starts[lap])
    return tuple(out)


def resample_locations(
    samples: Iterable[WireLocation], origin: datetime, t0: float, step: float, count: int
) -> dict[int, bytes]:
    """Each driver's latest location at ``t0 + i * step`` (at most ``step`` old), packed."""
    grids: dict[int, array[int]] = {}
    for s in sorted(samples, key=lambda s: s.date):
        t = (s.date - origin).total_seconds()
        i = int((t - t0) // step) + 1  # first grid point at or after this sample
        if not 0 <= i < count or not -32767 <= s.x <= 32767 or not -32767 <= s.y <= 32767:  # noqa: PLR2004
            continue
        grid = grids.get(s.driver_number)
        if grid is None:
            grid = grids[s.driver_number] = array("h", [MISSING_XY] * (2 * count))
        grid[2 * i] = s.x
        grid[2 * i + 1] = s.y
    return {number: grid.tobytes() for number, grid in grids.items()}


# -- compact serialisation (the bundled simulation) ----------------------------------------


def to_compact(rec: Recording, cars: CarPositions | None) -> dict[str, Any]:
    """A small JSON-able form: column lists, times rounded to 0.1 s."""
    s = rec.session

    def r(values: Sequence[float]) -> list[float | None]:
        return [None if math.isnan(v) else round(v, 3) for v in values]

    return {
        "session": {
            "session_key": s.session_key,
            "session_name": s.session_name,
            "meeting_name": s.meeting_name,
            "circuit_key": s.circuit_key,
            "circuit_name": s.circuit_name,
            "country_code": s.country_code,
            "year": s.year,
            "date_start": s.date_start.isoformat(),
            "date_end": s.date_end.isoformat(),
        },
        "origin": rec.origin.isoformat(),
        "start": rec.start,
        "end": rec.end,
        "total_laps": rec.total_laps,
        "drivers": [[d.number, d.code, d.name, d.team, _hex(d.colour)] for d in rec.drivers],
        "timing": [
            {
                "n": t.number,
                "pos": [[round(x, 1) for x in t.position.times], list(map(int, t.position.values))],
                "gap": [[round(x, 1) for x in t.gap.times], r(t.gap.values)],
                "int": [[round(x, 1) for x in t.interval.times], r(t.interval.values)],
                "laps": [round(x, 1) for x in t.lap_starts],
            }
            for t in rec.timing
        ],
        "stints": [
            [x.driver, x.lap_start, x.lap_end, x.compound, x.tyre_age_at_start] for x in rec.stints
        ],
        "pits": [[round(p.t, 1), p.driver, p.lap, p.lane_s, p.stop_s] for p in rec.pits],
        "messages": [
            [round(m.t, 1), m.lap, m.category, m.flag, m.scope, m.sector, m.text]
            for m in rec.messages
        ],
        "result": [[x.position, x.driver, x.laps, x.status, x.gap] for x in rec.result],
        "cars": None
        if cars is None
        else {
            "t0": cars.t0,
            "step": cars.step,
            "points": {str(n): _delta_encode(p) for n, p in cars.points},
        },
    }


def _hex(colour: tuple[int, int, int] | None) -> str | None:
    return None if colour is None else "".join(f"{c:02X}" for c in colour)


def _delta_encode(packed: bytes) -> list[int]:
    """x, y pairs as deltas from the previous known point (small ints compress well).

    A missing point is ``[MISSING_XY]`` in the stream: one value instead of two.
    """
    values = array("h")
    values.frombytes(packed)
    out: list[int] = []
    px = py = 0
    for i in range(0, len(values), 2):
        x, y = values[i], values[i + 1]
        if x == MISSING_XY:
            out.append(MISSING_XY)
            continue
        out += [x - px, y - py]
        px, py = x, y
    return out


def _delta_decode(stream: Sequence[int]) -> bytes:
    values = array("h")
    px = py = 0
    i = 0
    while i < len(stream):
        if stream[i] == MISSING_XY:
            values += array("h", [MISSING_XY, MISSING_XY])
            i += 1
            continue
        px, py = px + stream[i], py + stream[i + 1]
        values += array("h", [px, py])
        i += 2
    return values.tobytes()


def _nan(values: Sequence[float | None]) -> tuple[float, ...]:
    return tuple(float("nan") if v is None else float(v) for v in values)


def from_compact(data: Mapping[str, Any]) -> tuple[Recording, CarPositions | None]:
    s = data["session"]
    origin = datetime.fromisoformat(data["origin"])
    session = SessionInfo(
        session_key=s["session_key"],
        session_name=s["session_name"],
        meeting_name=s["meeting_name"],
        circuit_key=s["circuit_key"],
        circuit_name=s["circuit_name"],
        country_code=s["country_code"],
        year=s["year"],
        date_start=datetime.fromisoformat(s["date_start"]),
        date_end=datetime.fromisoformat(s["date_end"]),
    )
    rec = Recording(
        session=session,
        origin=origin,
        start=data["start"],
        end=data["end"],
        drivers=tuple(
            Driver(n, code, name, team, parse_colour(colour))
            for n, code, name, team, colour in data["drivers"]
        ),
        timing=tuple(
            DriverTiming(
                number=t["n"],
                position=Series(tuple(t["pos"][0]), tuple(float(v) for v in t["pos"][1])),
                gap=Series(tuple(t["gap"][0]), _nan(t["gap"][1])),
                interval=Series(tuple(t["int"][0]), _nan(t["int"][1])),
                lap_starts=tuple(t["laps"]),
            )
            for t in data["timing"]
        ),
        stints=tuple(Stint(*x) for x in data["stints"]),
        pits=tuple(PitStop(*x) for x in data["pits"]),
        messages=tuple(Message(*x) for x in data["messages"]),
        result=tuple(ResultRow(*x) for x in data["result"]),
        total_laps=data["total_laps"],
    )
    raw_cars = data.get("cars")
    cars = None
    if raw_cars is not None:
        cars = CarPositions(
            session_key=session.session_key,
            origin=origin,
            t0=raw_cars["t0"],
            step=raw_cars["step"],
            points=tuple(
                (int(n), _delta_decode(stream)) for n, stream in sorted(raw_cars["points"].items())
            ),
        )
    return rec, cars
