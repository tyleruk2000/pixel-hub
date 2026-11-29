"""Deterministic stand-ins for owner-configured sources (simulation mode, demos, tests).

The real shape of a topic or a custom JSON document is unknown here, so every
simulated source produces a number between 0 and 100 that drifts slowly and
depends only on the time and the source's name. Apps apply only the formatters
of an expression to simulated values (``Extractor.apply(..., skip_path=True)``).
"""

from __future__ import annotations

import math
import zlib
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime

    from pydantic import JsonValue

PERIOD_S = 600.0


def wave(seed: str, now: datetime) -> float:
    """0-100, one slow cycle every ten minutes, phase and level set by ``seed``."""
    h = zlib.crc32(seed.encode())
    phase = (h & 0xFFFF) / 0xFFFF * 2 * math.pi
    level = 25 + (h >> 16) % 50
    t = now.timestamp() / PERIOD_S * 2 * math.pi
    value = level + 20 * math.sin(t + phase) + 4 * math.sin(7 * t + phase)
    return round(min(100.0, max(0.0, value)), 1)


@dataclass(frozen=True, slots=True)
class SimulatedNumber:
    seed: str

    def sample(self, now: datetime) -> JsonValue:
        return wave(self.seed, now)


@dataclass(frozen=True, slots=True)
class SimulatedEntity:
    """A Home Assistant state with a simulated numeric state."""

    entity_id: str

    def sample(self, now: datetime) -> JsonValue:
        return {
            "state": str(wave(self.entity_id, now)),
            "attributes": {"friendly_name": self.entity_id.split(".", 1)[-1]},
            "last_changed": now.isoformat(),
        }
