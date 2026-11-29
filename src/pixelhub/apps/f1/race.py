"""The state of a recorded session at one moment: classification, lap, flags, messages.

Pure functions of a ``Recording`` and a time offset ``t`` (seconds after its
origin), so replays, live timing and tests share one implementation.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass
from enum import StrEnum

from pixelhub.providers.f1.recording import Message, Recording, Stint

CHANGE_WINDOW = 90.0
"""Seconds over which a position change shows as an arrow (about a lap)."""
TICKER_SECONDS = 300.0
"""A race-control message stays in the ticker this long (recording time)."""
CARD_SECONDS = 8.0
"""How long a takeover card stays up (wall time)."""


class TrackStatus(StrEnum):
    PRE = "pre"
    """Before the start."""
    GREEN = "green"
    YELLOW = "yellow"
    VSC = "vsc"
    SC = "sc"
    RED = "red"
    FINISHED = "finished"


@dataclass(frozen=True, slots=True)
class Car:
    position: int
    number: int
    code: str
    team: str
    colour: tuple[int, int, int] | None
    gap: float | None
    """To the leader: seconds, ``-n`` for n laps; None unknown or the leader."""
    interval: float | None
    """To the car ahead, same encoding."""
    lap: int
    compound: str | None
    tyre_age: int | None
    change: int
    """Places gained (+) or lost (-) over ``CHANGE_WINDOW``."""
    in_pit: bool


@dataclass(frozen=True, slots=True)
class RaceMoment:
    t: float
    lap: int
    """The leader's lap (0 before the start)."""
    total_laps: int | None
    status: TrackStatus
    cars: tuple[Car, ...]
    message: Message | None
    """The latest notable race-control message."""
    card: Message | None
    """A safety car, red flag or chequered flag message that just happened."""


# -- race control --------------------------------------------------------------------------

CARD_KINDS = ("safety_car", "red_flag", "finish")


def card_kind(m: Message) -> str | None:
    """``safety_car``, ``red_flag`` or ``finish`` for takeover-worthy messages."""
    text = m.text.upper()
    if m.category == "SafetyCar" and "DEPLOYED" in text:
        return "safety_car"
    if m.flag == "RED":
        return "red_flag"
    if m.flag == "CHEQUERED":
        return "finish"
    return None


def notable(m: Message) -> bool:
    """Worth the ticker: flags, safety cars, penalties and investigations, not noise."""
    text = m.text.upper()
    if m.category == "SafetyCar" or m.flag in ("RED", "CHEQUERED", "GREEN"):
        return True
    if m.category == "Flag":
        return m.flag not in {"CLEAR", "BLUE"}
    if m.category == "SessionStatus":
        return True
    if "DELETED" in text or "REINSTATED" in text:
        return False
    return "PENALTY" in text or "INVESTIGAT" in text or "DRS" in text


@dataclass(slots=True)
class _Flags:
    """Race-control state while folding messages in time order."""

    yellow: set[int]
    neutral: TrackStatus | None = None
    red: bool = False
    finished: bool = False

    def apply(self, m: Message) -> None:
        text = m.text.upper()
        if m.flag == "CHEQUERED":
            self.finished = True
        elif m.flag == "RED":
            self.red = True
        elif m.category == "SafetyCar":
            if "DEPLOYED" in text:
                self.neutral = TrackStatus.VSC if "VIRTUAL" in text else TrackStatus.SC
            elif "ENDING" in text and self.neutral is TrackStatus.VSC:
                self.neutral = None
        elif m.flag in ("YELLOW", "DOUBLE YELLOW") and m.scope == "Sector" and m.sector:
            self.yellow.add(m.sector)
        elif m.flag in ("CLEAR", "GREEN"):
            if m.scope == "Sector" and m.sector:
                self.yellow.discard(m.sector)
            else:  # track clear / green light: the neutralisation is over
                self.yellow.clear()
                self.neutral = None
                self.red = False


def track_status(messages: tuple[Message, ...], t: float, start: float) -> TrackStatus:
    """Fold race control up to ``t``: the most severe condition still in force."""
    flags = _Flags(set())
    for m in messages:
        if m.t > t:
            break
        flags.apply(m)
    if flags.finished:
        return TrackStatus.FINISHED
    if flags.red:
        return TrackStatus.RED
    if flags.neutral is not None:
        return flags.neutral
    if t < start:
        return TrackStatus.PRE
    return TrackStatus.YELLOW if flags.yellow else TrackStatus.GREEN


# -- the classification --------------------------------------------------------------------


def _known(value: float | None) -> float | None:
    return None if value is None or math.isnan(value) else value


def _stint(stints: tuple[Stint, ...], driver: int, lap: int) -> Stint | None:
    found = None
    for s in stints:
        if s.driver == driver and s.lap_start <= max(lap, 1):
            found = s
    return found


def moment(rec: Recording, t: float, *, card_window: float = CARD_SECONDS) -> RaceMoment:
    """Everything shown at offset ``t``. ``card_window`` is in recording seconds."""
    t = max(0.0, min(t, rec.end))
    cars: list[Car] = []
    pit_lane = {p.driver for p in rec.pits if p.t <= t < p.t + (p.lane_s or 25.0)}
    for timing in rec.timing:
        position = timing.position.at(t)
        driver = rec.driver(timing.number)
        if position is None or driver is None:
            continue
        lap = bisect.bisect_right(timing.lap_starts, t)
        if rec.total_laps is not None:
            lap = min(lap, rec.total_laps)
        stint = _stint(rec.stints, timing.number, lap)
        before = timing.position.changed(t, CHANGE_WINDOW)
        cars.append(
            Car(
                position=int(position),
                number=timing.number,
                code=driver.code,
                team=driver.team,
                colour=driver.colour,
                gap=_known(timing.gap.at(t)),
                interval=_known(timing.interval.at(t)),
                lap=lap,
                compound=stint.compound if stint else None,
                tyre_age=stint.tyre_age_at_start + max(0, lap - stint.lap_start) if stint else None,
                change=int(before - position) if before is not None and t >= rec.start else 0,
                in_pit=timing.number in pit_lane,
            )
        )
    cars.sort(key=lambda c: c.position)
    shown = [m for m in rec.messages if m.t <= t]
    message = next((m for m in reversed(shown) if notable(m) and t - m.t <= TICKER_SECONDS), None)
    card = next(
        (m for m in reversed(shown) if card_kind(m) and t - m.t <= card_window),
        None,
    )
    leader_lap = max((c.lap for c in cars), default=0)
    return RaceMoment(
        t=t,
        lap=leader_lap if t >= rec.start else 0,
        total_laps=rec.total_laps,
        status=track_status(rec.messages, t, rec.start),
        cars=tuple(cars),
        message=message,
        card=card,
    )


def crossed(rec: Recording, after: float, until: float) -> list[tuple[str, Message]]:
    """Takeover-worthy messages with ``after < t <= until`` (for app events)."""
    return [
        (kind, m)
        for m in rec.messages
        if after < m.t <= until
        for kind in (card_kind(m),)
        if kind is not None
    ]


def format_gap(value: float | None) -> str | None:
    """``+0.6``, ``+12.3``, ``+1:41``, ``+1L``; None for unknown."""
    if value is None:
        return None
    if value < 0:
        return f"+{round(-value)}L"
    if value >= 100:  # noqa: PLR2004
        minutes, seconds = divmod(int(value), 60)
        return f"+{minutes}:{seconds:02d}"
    return f"+{value:.1f}"
