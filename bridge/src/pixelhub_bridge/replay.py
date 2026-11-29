"""Replay mode: the synthetic sims through the real adapters, on any OS.

``replay_runner`` builds a ``Runner`` whose sources are the real iRacing and
MSFS adapters wired to the fakes, with the replay clock; ``export`` steps it in
virtual time and returns every message (the bundled recordings are made this
way, see ``bridge/README.md``).
"""

from __future__ import annotations

import gzip
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pixelhub_bridge.fakes import FakeIrsdk, FakeSimConnect
from pixelhub_bridge.runner import Runner
from pixelhub_bridge.sources.base import SimSource
from pixelhub_bridge.sources.iracing import IRacingSource
from pixelhub_bridge.sources.msfs import MsfsSource
from pixelhub_bridge.synth import RaceStint, ShortHop
from pixelhub_bridge.throttle import Rates

SIMS = ("iracing", "msfs")
LEAD_IN_S = 1.0
"""The fake sim starts this long after the bridge, so the recording opens with the
bridge finding it."""


def replay_source(sim: str, clock: Callable[[], float]) -> tuple[SimSource, float]:
    """An adapter on a fake sim, and how long the recording runs."""
    if sim == "iracing":
        race = RaceStint()
        return IRacingSource(lambda: FakeIrsdk(race, clock, LEAD_IN_S)), race.duration
    if sim == "msfs":
        flight = ShortHop()
        return MsfsSource(lambda: FakeSimConnect(flight, clock, LEAD_IN_S)), flight.duration
    raise ValueError(f"no replay for {sim!r} (choose {', '.join(SIMS)})")


def replay_runner(sim: str, clock: Callable[[], float], rates: Rates) -> tuple[Runner, float]:
    source, duration = replay_source(sim, clock)
    return Runner([source], rates, probe_s=0.5), duration + LEAD_IN_S


def export(sim: str, rates: Rates) -> list[dict[str, Any]]:
    """Every message a bridge would send over one replay, ``t`` from 0, in virtual time."""
    now = 0.0
    runner, duration = replay_runner(sim, lambda: now, rates)
    messages: list[dict[str, Any]] = []
    while now <= duration + 2.0:
        messages.extend(runner.step(now))
        now = round(now + runner.interval, 6)
    return messages


def write_recording(messages: list[dict[str, Any]], path: Path) -> None:
    lines = "".join(json.dumps(m, separators=(",", ":"), sort_keys=True) + "\n" for m in messages)
    # mtime=0: the same messages always give the same bytes
    path.write_bytes(gzip.compress(lines.encode(), compresslevel=9, mtime=0))
