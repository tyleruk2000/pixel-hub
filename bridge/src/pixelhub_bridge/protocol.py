"""Building protocol v1 messages (docs/sim-bridge.md; schema in
``protocol/sim-bridge/v1/messages.schema.json``)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

PROTOCOL_VERSION = 1
MAX_MESSAGE_BYTES = 64 * 1024
Kind = Literal["status", "telemetry", "session", "standings", "event"]
KINDS: tuple[Kind, ...] = ("status", "telemetry", "session", "standings", "event")


@dataclass(frozen=True, slots=True)
class Sample:
    """What a source read: one kind of data for one simulator, at ``at`` (Unix s)."""

    sim: str
    kind: Kind
    data: dict[str, Any]
    at: float


class Sequencer:
    """Numbers messages; one per bridge process."""

    def __init__(self) -> None:
        self._next = 0

    def envelope(self, sample: Sample) -> dict[str, Any]:
        seq = self._next
        self._next += 1
        return {
            "v": PROTOCOL_VERSION,
            "sim": sample.sim,
            "kind": sample.kind,
            "seq": seq,
            "t": round(sample.at, 3),
            "data": sample.data,
        }


def encode(message: dict[str, Any]) -> str:
    text = json.dumps(message, separators=(",", ":"), allow_nan=False)
    if len(text.encode()) > MAX_MESSAGE_BYTES:
        raise ValueError(f"message larger than {MAX_MESSAGE_BYTES} bytes")
    return text


def clean(value: Any) -> Any:  # noqa: ANN401 - JSON in, JSON out
    """Round floats (smaller messages, stable change detection) and drop NaN/inf."""
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):  # noqa: PLR0124 - NaN
            return None
        return round(value, 3)
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    return value
