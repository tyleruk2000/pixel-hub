"""Playback transport: where in the recording a replay is, driven by the app's actions.

The F1 app keeps one ``Transport`` in its storage, so a replay survives settings
changes and restarts of PixelHub (an anchored replay carries on in step with the TV
recording it follows). The actions are pure functions here:

* ``play``: from stopped, starts at the beginning; from paused, resumes there;
* ``pause``: frozen where it is; ``restart``: from the beginning, playing;
* ``stop``: back to the season screens (speed and sync delay are kept);
* ``with_speed``: re-anchored where it is now, continuing at the new speed;
* ``with_delay``: the anchor stays, so playback shifts by the change.

A fresh ``playing`` transport is *pending* until the session's data has arrived
(``anchor``), so loading time does not eat into the replay. Positions are recording
offsets in seconds (see ``Recording``); time maps through the providers' ``Replay``
helper on the injected clock. A transport for another session than the configured
one is reset to stopped (``adopt``).
"""

from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Literal

from pydantic import JsonValue

from pixelhub.providers import Replay

if TYPE_CHECKING:
    from pixelhub.providers.f1.recording import Recording

Playback = Literal["stopped", "playing", "paused"]
SPEEDS: tuple[float, ...] = (1, 2, 5, 10, 20, 60)
MIN_DELAY = -600
MAX_DELAY = 3600
"""Sync delay bounds in seconds (data leading or lagging the TV picture)."""


@dataclass(frozen=True, slots=True)
class Transport:
    session: tuple[Hashable, ...]
    state: Playback
    speed: float
    delay: float
    anchor_pos: float
    """Recording offset shown at ``anchor_wall + delay``."""
    anchor_wall: datetime | None
    """None while pending (playing, but no data yet) and while not playing."""

    def _replay(self) -> Replay[None] | None:
        """Wall time to recording time (on a fixed epoch), or None unless playing."""
        if self.state != "playing" or self.anchor_wall is None:
            return None
        return Replay(
            [],
            started_at=self.anchor_wall,
            speed=self.speed,
            delay=timedelta(seconds=self.delay),
            origin=_EPOCH + timedelta(seconds=self.anchor_pos),
        )

    def offset(self, now: datetime) -> float:
        """Recording offset at ``now``, unclamped (needs no recording)."""
        playing = self._replay()
        if playing is None:
            return self.anchor_pos
        return (playing.position(now) - _EPOCH).total_seconds()

    def position(self, rec: Recording, now: datetime) -> float:
        """Recording offset at ``now``, clamped to the recording."""
        return max(0.0, min(self.offset(now), rec.end))

    def starts_in(self, now: datetime) -> float:
        """Wall seconds until data starts moving (a positive delay at the start)."""
        playing = self._replay()
        if playing is None:
            return 0.0
        return max(0.0, (playing.wall_time(_EPOCH) - now).total_seconds())

    @property
    def pending(self) -> bool:
        return self.state == "playing" and self.anchor_wall is None

    def anchor(self, now: datetime) -> Transport:
        """Start a pending transport now."""
        return replace(self, anchor_wall=now) if self.pending else self


def stopped(session: tuple[Hashable, ...]) -> Transport:
    return Transport(session, "stopped", 1, 0, 0.0, None)


def adopt(stored: Transport | None, session: tuple[Hashable, ...]) -> Transport:
    """The stored transport if it is for ``session``, else a stopped one."""
    return stored if stored is not None and stored.session == session else stopped(session)


def _here(tr: Transport, rec: Recording | None, now: datetime) -> float:
    return tr.position(rec, now) if rec is not None else max(0.0, tr.offset(now))


def _resume_at(tr: Transport, position: float, now: datetime) -> Transport:
    """Playing from ``position`` now, without waiting for the sync delay."""
    wall = now - timedelta(seconds=tr.delay)
    return replace(tr, state="playing", anchor_pos=position, anchor_wall=wall)


def play(tr: Transport, rec: Recording | None, now: datetime) -> Transport:
    del rec
    if tr.state == "paused":
        return _resume_at(tr, tr.anchor_pos, now)
    if tr.state == "stopped":
        return replace(tr, state="playing", anchor_pos=0.0, anchor_wall=None)
    return tr


def pause(tr: Transport, rec: Recording | None, now: datetime) -> Transport:
    if tr.state != "playing":
        return tr
    return replace(tr, state="paused", anchor_pos=_here(tr, rec, now), anchor_wall=None)


def restart(tr: Transport, rec: Recording | None, now: datetime) -> Transport:
    del rec, now
    return replace(tr, state="playing", anchor_pos=0.0, anchor_wall=None)


def stop(tr: Transport, rec: Recording | None, now: datetime) -> Transport:
    del rec, now
    return replace(tr, state="stopped", anchor_pos=0.0, anchor_wall=None)


def with_speed(tr: Transport, step: int, rec: Recording | None, now: datetime) -> Transport:
    """The next speed up (``step`` 1) or down (-1) in ``SPEEDS``."""
    index = min(range(len(SPEEDS)), key=lambda i: abs(SPEEDS[i] - tr.speed))
    speed = SPEEDS[max(0, min(len(SPEEDS) - 1, index + step))]
    if speed == tr.speed:
        return tr
    if tr.state != "playing" or tr.anchor_wall is None or tr.starts_in(now) > 0:
        return replace(tr, speed=speed)
    return _resume_at(replace(tr, speed=speed), _here(tr, rec, now), now)


def with_delay(tr: Transport, change: float) -> Transport:
    return replace(tr, delay=max(MIN_DELAY, min(MAX_DELAY, tr.delay + change)))


def to_json(tr: Transport) -> JsonValue:
    session: list[JsonValue] = [
        p if isinstance(p, str | int | None) else str(p) for p in tr.session
    ]
    return {
        "session": session,
        "state": tr.state,
        "speed": tr.speed,
        "delay": tr.delay,
        "anchor_pos": tr.anchor_pos,
        "anchor_wall": tr.anchor_wall.isoformat() if tr.anchor_wall else None,
    }


def from_json(raw: object) -> Transport | None:
    """A stored transport, or None if missing or unreadable."""
    if not isinstance(raw, dict):
        return None
    try:
        wall = raw.get("anchor_wall")
        tr = Transport(
            tuple(raw["session"]),
            raw["state"],
            float(raw["speed"]),
            float(raw["delay"]),
            float(raw["anchor_pos"]),
            datetime.fromisoformat(wall) if isinstance(wall, str) else None,
        )
    except (KeyError, TypeError, ValueError):
        return None
    return tr if tr.state in {"stopped", "playing", "paused"} else None


_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)
