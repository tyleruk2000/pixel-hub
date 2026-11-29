"""Bundled recordings: protocol messages a bridge in replay mode sends, for simulation
mode, demos and golden tests.

The recordings are synthetic (generated deterministically by the bridge's
``pixelhub_bridge.synth`` and normalised by the bridge's real adapters, see
``bridge/README.md``); they are not captured from iRacing or MSFS. Each line of
``data/<name>.jsonl.gz`` is one message envelope with ``t`` in seconds from the
start. A bridge test checks these copies match a fresh export.
"""

from __future__ import annotations

import bisect
import gzip
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache
from importlib import resources

from pixelhub.integrations.simbridge.protocol import Message, parse_message
from pixelhub.integrations.simbridge.state import SimEvent, SimState, Stamped

RECORDINGS = {"iracing": "iracing_race", "msfs": "msfs_flight", "xplane": "msfs_flight"}
EVENT_WINDOW_S = 120.0


@cache
def load_recording(name: str) -> tuple[Message, ...]:
    data = resources.files("pixelhub.integrations.simbridge").joinpath(f"data/{name}.jsonl.gz")
    with data.open("rb") as raw, gzip.open(raw, "rt", encoding="utf-8") as lines:
        return tuple(parse_message(json.loads(line)) for line in lines if line.strip())


@dataclass(frozen=True)
class RecordedSim:
    """Plays a recording in a loop, aligned to the wall clock: the state at ``now`` is
    what the server would hold ``now.timestamp() % duration`` seconds into it."""

    sim: str
    messages: tuple[Message, ...]

    @classmethod
    def bundled(cls, sim: str) -> RecordedSim:
        return cls(sim, load_recording(RECORDINGS.get(sim, "iracing_race")))

    @property
    def duration(self) -> float:
        return self.messages[-1].t + 1.0 if self.messages else 1.0

    def at_offset(self, offset: float, now: datetime) -> SimState:
        """The state ``offset`` seconds into the recording, received as of ``now``."""
        times = [m.t for m in self.messages]
        end = bisect.bisect_right(times, offset)
        state = SimState(self.sim)
        latest: dict[str, Message] = {}
        events: list[SimEvent] = []
        for message in self.messages[:end]:
            if message.kind == "event":
                if offset - message.t <= EVENT_WINDOW_S:
                    events.append(SimEvent(message.seq, _at(now, offset, message), message.data))
            elif message.kind == "status" and not message.data.connected:
                latest = {"status": message}
                events = []
            else:
                latest[message.kind] = message
        for kind, message in latest.items():
            stamped = Stamped(message.data, _at(now, offset, message), message.seq)
            state = _with(state, kind, stamped)
        return SimState(
            self.sim,
            state.status,
            state.telemetry,
            state.session,
            state.standings,
            tuple(events[-16:]),
        )

    def sample(self, now: datetime) -> SimState:
        return self.at_offset(now.timestamp() % self.duration, now)

    def offset_of(self, predicate: str) -> float:
        """The time of the first event of type ``predicate`` (for tests and demos)."""
        for message in self.messages:
            if message.kind == "event" and message.data.type == predicate:
                return message.t
        raise LookupError(predicate)


def _at(now: datetime, offset: float, message: Message) -> datetime:
    return now - timedelta(seconds=max(0.0, offset - message.t))


def _with(state: SimState, kind: str, stamped: Stamped[object]) -> SimState:
    fields = {
        "status": state.status,
        "telemetry": state.telemetry,
        "session": state.session,
        "standings": state.standings,
    }
    fields[kind] = stamped
    return SimState(state.sim, **fields)  # type: ignore[arg-type]
