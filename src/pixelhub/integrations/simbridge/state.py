"""What apps get: the latest of each message kind for one simulator (latest-value
semantics), and the last few events with their sequence numbers.

``SimState`` is immutable and cheap to rebuild (``with_message`` replaces one
reference), so 20 telemetry messages a second cost 20 small objects, and apps
compare ``events`` by ``seq`` to see what is new.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Generic, TypeVar

from pixelhub.integrations.simbridge.protocol import (
    Event,
    FlightSession,
    FlightTelemetry,
    IRacingSession,
    IRacingStandings,
    IRacingTelemetry,
    Message,
    Status,
)

if TYPE_CHECKING:
    from datetime import datetime

MAX_EVENTS = 16
T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class Stamped(Generic[T]):
    value: T
    received_at: datetime
    seq: int


@dataclass(frozen=True, slots=True)
class SimEvent:
    seq: int
    received_at: datetime
    event: Event


@dataclass(frozen=True, slots=True)
class SimState:
    """The latest data from the bridge for one simulator."""

    sim: str
    status: Stamped[Status] | None = None
    telemetry: Stamped[Any] | None = None
    session: Stamped[Any] | None = None
    standings: Stamped[Any] | None = None
    events: tuple[SimEvent, ...] = ()

    @property
    def sim_running(self) -> bool:
        """The bridge says the simulator is running (False before any status)."""
        return self.status is not None and self.status.value.connected

    def with_message(self, message: Message, at: datetime) -> SimState:
        if message.kind == "event":
            event = SimEvent(message.seq, at, message.data)
            return dataclasses.replace(self, events=(*self.events, event)[-MAX_EVENTS:])
        stamped = Stamped(message.data, at, message.seq)
        if message.kind == "status" and not message.data.connected:
            # The sim closed: drop what it said so nothing old is drawn as current.
            return SimState(self.sim, status=stamped, events=self.events)
        return SimState(
            self.sim,
            stamped if message.kind == "status" else self.status,
            stamped if message.kind == "telemetry" else self.telemetry,
            stamped if message.kind == "session" else self.session,
            stamped if message.kind == "standings" else self.standings,
            self.events,
        )

    def events_after(self, seq: int) -> list[SimEvent]:
        return [e for e in self.events if e.seq > seq]


@dataclass(frozen=True, slots=True)
class IRacingView:
    """Typed accessors for an iRacing ``SimState``."""

    state: SimState

    @property
    def telemetry(self) -> IRacingTelemetry | None:
        stamped = self.state.telemetry
        return stamped.value if stamped and isinstance(stamped.value, IRacingTelemetry) else None

    @property
    def session(self) -> IRacingSession | None:
        stamped = self.state.session
        return stamped.value if stamped and isinstance(stamped.value, IRacingSession) else None

    @property
    def standings(self) -> IRacingStandings | None:
        stamped = self.state.standings
        value = stamped.value if stamped else None
        return value if isinstance(value, IRacingStandings) else None


@dataclass(frozen=True, slots=True)
class FlightView:
    state: SimState

    @property
    def telemetry(self) -> FlightTelemetry | None:
        stamped = self.state.telemetry
        return stamped.value if stamped and isinstance(stamped.value, FlightTelemetry) else None

    @property
    def session(self) -> FlightSession | None:
        stamped = self.state.session
        return stamped.value if stamped and isinstance(stamped.value, FlightSession) else None
