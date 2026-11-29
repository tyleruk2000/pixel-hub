"""Playback transport: where in the recording a replay is, across config changes.

Saving settings replaces the app instance, so the transport lives in a small
process-wide table keyed by app id. ``reconcile`` turns the previous transport
and the new settings into the next one:

* only ``delay_s`` changed: the anchor stays, so playback shifts by the change;
* ``speed`` changed: re-anchored where it is now, continuing at the new speed;
* ``paused``: frozen where it is; ``playing`` again resumes from there;
* ``stopped`` or a different session: back to the start.

A fresh ``playing`` transport is *pending* until the session's data has arrived
(``anchor``), so loading time does not eat into the replay. Positions are
recording offsets in seconds (see ``Recording``); time maps through the
providers' ``Replay`` helper on the injected clock.
"""

from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from pixelhub.providers import Replay

if TYPE_CHECKING:
    from pixelhub.apps.f1.config import F1Config, Playback
    from pixelhub.providers.f1.recording import Recording


@dataclass(frozen=True, slots=True)
class Transport:
    session: tuple[Hashable, ...]
    state: Playback
    speed: float
    delay: float
    anchor_pos: float
    """Recording offset shown at ``anchor_wall + delay``."""
    anchor_wall: datetime | None
    """None while pending (playing, but no data yet)."""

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

    def anchor(self, now: datetime) -> Transport:
        """Start a pending transport now."""
        if self.state == "playing" and self.anchor_wall is None:
            return replace(self, anchor_wall=now)
        return self


def reconcile(
    previous: Transport | None, config: F1Config, rec: Recording | None, now: datetime
) -> Transport:
    session = config.spec.params
    fresh = Transport(session, config.playback, config.speed, config.delay_s, 0.0, None)
    if (
        previous is None
        or previous.session != session
        or previous.state == "stopped"
        or config.playback == "stopped"
    ):
        return fresh
    here = previous.position(rec, now) if rec is not None else max(0.0, previous.offset(now))
    if config.playback == "paused":
        return replace(fresh, anchor_pos=here)
    if previous.state == "paused":
        return replace(fresh, anchor_pos=here, anchor_wall=now - timedelta(seconds=config.delay_s))
    if previous.anchor_wall is None:
        return fresh  # still pending: nothing to keep
    if config.speed != previous.speed:
        return replace(fresh, anchor_pos=here, anchor_wall=now - timedelta(seconds=config.delay_s))
    return replace(previous, delay=config.delay_s)


_TRANSPORTS: dict[str, Transport] = {}
_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)


def load(app_id: str) -> Transport | None:
    return _TRANSPORTS.get(app_id)


def save(app_id: str, transport: Transport) -> None:
    _TRANSPORTS[app_id] = transport
