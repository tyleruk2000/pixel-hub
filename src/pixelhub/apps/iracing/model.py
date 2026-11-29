"""iRacing maths, free of drawing: flags, shift lights, fuel, relative gaps, standings.

Flag bits are ``irsdk_Flags`` from the iRacing SDK (``irsdk_defines.h``, mirrored
by pyirsdk's ``Flags``). Fuel use is *measured* here, lap by lap, from the
bridge's fuel level at each start/finish crossing; everything derived from it
is an estimate and is labelled EST on screen.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import IntFlag
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pixelhub.integrations.simbridge.protocol import (
        IRacingDriver,
        IRacingSession,
        IRacingStandings,
        IRacingTelemetry,
    )


class Flag(IntFlag):
    CHECKERED = 0x0001
    WHITE = 0x0002
    GREEN = 0x0004
    YELLOW = 0x0008
    RED = 0x0010
    BLUE = 0x0020
    DEBRIS = 0x0040
    CROSSED = 0x0080
    YELLOW_WAVING = 0x0100
    ONE_LAP_TO_GREEN = 0x0200
    GREEN_HELD = 0x0400
    TEN_TO_GO = 0x0800
    FIVE_TO_GO = 0x1000
    RANDOM_WAVING = 0x2000
    CAUTION = 0x4000
    CAUTION_WAVING = 0x8000
    BLACK = 0x010000
    DISQUALIFY = 0x020000
    SERVICIBLE = 0x040000
    FURLED = 0x080000
    REPAIR = 0x100000


@dataclass(frozen=True, slots=True)
class FlagState:
    key: str
    """Stable id: ``green``, ``yellow``, ``blue``, ... (event kinds use it)."""
    label: str
    colour: tuple[int, int, int]
    ink: tuple[int, int, int] = (0, 0, 0)
    """Text colour on a card in this colour."""
    takeover: bool = True


GREEN = FlagState("green", "GREEN", (40, 205, 90), takeover=False)
NONE = FlagState("none", "", (60, 60, 60), takeover=False)
FLAG_ORDER: tuple[tuple[Flag, FlagState], ...] = (
    (Flag.DISQUALIFY, FlagState("black", "DISQUALIFIED", (20, 20, 20), (255, 255, 255))),
    (Flag.BLACK, FlagState("black", "BLACK FLAG", (20, 20, 20), (255, 255, 255))),
    (Flag.REPAIR, FlagState("meatball", "REPAIR", (255, 120, 0))),
    (Flag.RED, FlagState("red", "RED FLAG", (235, 45, 45), (255, 255, 255))),
    (Flag.CHECKERED, FlagState("checkered", "CHEQUERED", (235, 235, 235))),
    (Flag.CAUTION_WAVING, FlagState("caution", "CAUTION", (255, 210, 0))),
    (Flag.CAUTION, FlagState("caution", "CAUTION", (255, 210, 0))),
    (Flag.YELLOW_WAVING, FlagState("yellow", "YELLOW", (255, 210, 0))),
    (Flag.YELLOW, FlagState("yellow", "YELLOW", (255, 210, 0))),
    (Flag.DEBRIS, FlagState("debris", "DEBRIS", (255, 160, 0))),
    (Flag.BLUE, FlagState("blue", "BLUE FLAG", (30, 110, 255), (255, 255, 255))),
    (Flag.WHITE, FlagState("white", "WHITE FLAG", (235, 235, 235))),
    (Flag.GREEN, GREEN),
)


def flag_state(bits: int) -> FlagState:
    """The one flag to show for ``SessionFlags``: the most important that is set."""
    flags = Flag(bits & 0x1FFFFF)
    for flag, state in FLAG_ORDER:
        if flag in flags:
            return state
    return NONE


# -- shift lights -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ShiftLights:
    first: float
    shift: float
    last: float
    blink: float

    @classmethod
    def of(cls, session: IRacingSession | None) -> ShiftLights | None:
        if session is None or not session.shift_first_rpm or not session.shift_last_rpm:
            return None
        first, last = session.shift_first_rpm, session.shift_last_rpm
        if last <= first:
            return None
        return cls(
            first,
            session.shift_rpm or last,
            last,
            session.shift_blink_rpm or session.redline_rpm or last,
        )

    def lit(self, rpm: float, count: int) -> int:
        """How many of ``count`` lights are on at ``rpm`` (all of them from ``last``)."""
        if rpm < self.first:
            return 0
        if rpm >= self.last:
            return count
        return max(1, math.ceil((rpm - self.first) / (self.last - self.first) * count))

    def blinking(self, rpm: float) -> bool:
        return rpm >= self.blink

    def shift_now(self, rpm: float) -> bool:
        return rpm >= self.shift


GREEN_UNTIL, AMBER_UNTIL = 0.45, 0.8
"""Shares of the strip lit green, then amber; the rest is red."""


def light_colour(index: int, count: int) -> tuple[int, int, int]:
    """Green, then amber, then red, as on a real wheel."""
    f = index / max(1, count - 1)
    if f < GREEN_UNTIL:
        return (40, 205, 90)
    if f < AMBER_UNTIL:
        return (255, 176, 0)
    return (235, 45, 45)


# -- fuel ---------------------------------------------------------------------------------

MAX_FUEL_LAPS = 5


@dataclass
class FuelTracker:
    """Measured litres per lap from fuel levels at successive start/finish crossings.
    A lap during which fuel went up (a pit stop) is not counted."""

    laps: list[float] = field(default_factory=list)
    _lap: int | None = None
    _at_start: float | None = None
    _refuelled: bool = False
    _last_level: float | None = None

    def feed(self, lap_completed: int, fuel_l: float | None) -> None:
        if fuel_l is None:
            return
        if self._last_level is not None and fuel_l > self._last_level + 0.05:
            self._refuelled = True
        self._last_level = fuel_l
        if self._lap is None:
            self._lap, self._at_start, self._refuelled = lap_completed, None, False
            return
        if lap_completed == self._lap:
            return
        if lap_completed == self._lap + 1 and self._at_start is not None and not self._refuelled:
            used = self._at_start - fuel_l
            if 0 < used < 200:  # noqa: PLR2004 - litres; anything else is a reset
                self.laps = [*self.laps, used][-MAX_FUEL_LAPS:]
        self._lap, self._at_start, self._refuelled = lap_completed, fuel_l, False

    @property
    def per_lap(self) -> float | None:
        return sum(self.laps) / len(self.laps) if self.laps else None


@dataclass(frozen=True, slots=True)
class FuelPlan:
    fuel_l: float | None
    per_lap_l: float | None
    laps_left: float | None
    """Laps the fuel lasts at the measured rate (EST)."""
    to_finish_l: float | None
    """Fuel still to add to reach the finish (EST); 0 when enough."""
    laps_to_go: float | None
    measured_laps: int = 0


def fuel_plan(tel: IRacingTelemetry, tracker: FuelTracker) -> FuelPlan:
    per_lap = tracker.per_lap
    laps_left = tel.fuel_l / per_lap if tel.fuel_l is not None and per_lap else None
    to_go = None
    if tel.session_laps_remain is not None:
        # SessionLapsRemainEx counts the lap in progress; take off what is done of it
        to_go = max(0.0, tel.session_laps_remain - (tel.lap_dist_pct or 0.0))
    to_finish = None
    if to_go is not None and per_lap is not None and tel.fuel_l is not None:
        to_finish = max(0.0, to_go * per_lap - tel.fuel_l)
    return FuelPlan(tel.fuel_l, per_lap, laps_left, to_finish, to_go, len(tracker.laps))


# -- standings and relative ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CarRow:
    car_idx: int
    position: int
    class_position: int
    number: str
    name: str
    short: str
    class_name: str
    class_colour: tuple[int, int, int] | None
    licence: str
    licence_colour: tuple[int, int, int] | None
    irating: int | None
    gap_s: float | None
    """Standings: behind the class leader. Relative: + ahead of you, - behind."""
    last_lap_s: float | None
    best_lap_s: float | None
    in_pit: bool
    is_player: bool
    laps_relative: int = 0
    """Relative: +1 a lap ahead of you on the road, -1 a lap down."""


def hex_rgb(value: str | None) -> tuple[int, int, int] | None:
    if not value or len(value) != 7:  # noqa: PLR2004 - "#rrggbb"
        return None
    return (int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16))


def short_name(name: str) -> str:
    """``Sam Carter`` → ``S. Carter``; iRacing names may carry a trailing digit."""
    parts = name.split()
    if len(parts) < 2:  # noqa: PLR2004
        return name
    return f"{parts[0][0]}. {parts[-1]}"


def _drivers(session: IRacingSession | None) -> dict[int, IRacingDriver]:
    return {d.car_idx: d for d in session.drivers} if session else {}


def _row(
    car_idx: int,
    drivers: dict[int, IRacingDriver],
    *,
    position: int,
    class_position: int,
    gap: float | None,
    last: float | None,
    best: float | None,
    in_pit: bool,
    player: int | None,
    laps_relative: int = 0,
) -> CarRow:
    d = drivers.get(car_idx)
    return CarRow(
        car_idx=car_idx,
        position=position,
        class_position=class_position,
        number=d.car_number if d else str(car_idx),
        name=d.name if d else f"Car {car_idx}",
        short=short_name(d.name) if d else f"Car {car_idx}",
        class_name=d.class_name if d else "",
        class_colour=hex_rgb(d.class_color) if d else None,
        licence=d.licence if d else "",
        licence_colour=hex_rgb(d.licence_color) if d else None,
        irating=d.irating if d else None,
        gap_s=gap,
        last_lap_s=last,
        best_lap_s=best,
        in_pit=in_pit,
        is_player=car_idx == player,
        laps_relative=laps_relative,
    )


def standings(
    session: IRacingSession | None, cars: IRacingStandings | None, *, class_only: bool
) -> list[CarRow]:
    """Classified cars by position; with ``class_only``, the player's class by class
    position, gaps to the class leader."""
    if cars is None:
        return []
    drivers = _drivers(session)
    player = session.player_car_idx if session else None
    player_class = drivers[player].class_id if player in drivers else None
    entries = [c for c in cars.cars if c.position > 0]
    if class_only and player_class is not None:
        entries = [
            c
            for c in entries
            if drivers.get(c.car_idx) and drivers[c.car_idx].class_id == player_class
        ]
        entries.sort(key=lambda c: c.class_position or 999)
    else:
        entries.sort(key=lambda c: c.position)
    leaders: dict[int, float] = {}
    for c in entries:
        cid = drivers[c.car_idx].class_id if c.car_idx in drivers else 0
        if cid not in leaders and c.f2_time_s is not None:
            leaders[cid] = c.f2_time_s
    rows = []
    for c in entries:
        cid = drivers[c.car_idx].class_id if c.car_idx in drivers else 0
        gap = c.f2_time_s - leaders[cid] if c.f2_time_s is not None and cid in leaders else None
        rows.append(
            _row(
                c.car_idx,
                drivers,
                position=c.position,
                class_position=c.class_position,
                gap=gap,
                last=c.last_lap_s,
                best=c.best_lap_s,
                in_pit=c.on_pit_road,
                player=player,
            )
        )
    return rows


def relative(
    session: IRacingSession | None,
    cars: IRacingStandings | None,
    tel: IRacingTelemetry | None,
    *,
    each_side: int = 3,
) -> list[CarRow]:
    """Cars nearest on track, ahead first; the gap is seconds on the road from
    ``CarIdxEstTime`` (wrapped by the player's best lap, else a typical lap)."""
    if session is None or cars is None or session.player_car_idx is None:
        return []
    player = session.player_car_idx
    me = next((c for c in cars.cars if c.car_idx == player), None)
    if me is None or me.est_time_s is None:
        return []
    lap_s = (tel.lap_best_s if tel else None) or me.best_lap_s or _typical_lap(cars)
    if not lap_s:
        return []
    drivers = _drivers(session)
    mine = me.lap + me.lap_dist_pct
    near: list[tuple[float, CarRow]] = []
    for c in cars.cars:
        if c.est_time_s is None or c.track_surface == -1:
            continue
        gap = (c.est_time_s - me.est_time_s + lap_s / 2) % lap_s - lap_s / 2
        if c.car_idx == player:
            gap = 0.0
        laps = round((c.lap + c.lap_dist_pct - mine) - gap / lap_s)
        near.append(
            (
                gap,
                _row(
                    c.car_idx,
                    drivers,
                    position=c.position,
                    class_position=c.class_position,
                    gap=gap,
                    last=c.last_lap_s,
                    best=c.best_lap_s,
                    in_pit=c.on_pit_road,
                    player=player,
                    laps_relative=laps,
                ),
            )
        )
    near.sort(key=lambda item: -item[0])
    index = next(i for i, (_, row) in enumerate(near) if row.is_player)
    return [row for _, row in near[max(0, index - each_side) : index + each_side + 1]]


def _typical_lap(cars: IRacingStandings) -> float | None:
    laps = sorted(c.best_lap_s for c in cars.cars if c.best_lap_s)
    return laps[len(laps) // 2] if laps else None


def strength_of_field(session: IRacingSession | None) -> int | None:
    """Mean iRating of the player's class (a simple estimate, labelled EST; iRacing's own
    SOF formula is not published in the SDK)."""
    if session is None or session.player_car_idx is None:
        return None
    drivers = _drivers(session)
    me = drivers.get(session.player_car_idx)
    ratings = [
        d.irating
        for d in session.drivers
        if d.irating
        and not d.is_pace_car
        and not d.is_spectator
        and (me is None or d.class_id == me.class_id)
    ]
    return round(sum(ratings) / len(ratings)) if ratings else None


# -- formatting ---------------------------------------------------------------------------


def lap_time(seconds: float | None) -> str | None:
    if seconds is None or seconds <= 0:
        return None
    minutes, rest = divmod(seconds, 60)
    return f"{int(minutes)}:{rest:06.3f}" if minutes else f"{rest:.3f}"


def delta_text(seconds: float | None) -> str | None:
    return None if seconds is None else f"{seconds:+.2f}"


def gap_text(seconds: float | None) -> str | None:
    return None if seconds is None else f"{seconds:+.1f}"


def clock_text(seconds: float | None) -> str | None:
    if seconds is None or seconds < 0:
        return None
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"
