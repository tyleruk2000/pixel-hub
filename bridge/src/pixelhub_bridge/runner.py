"""The poll loop: find a running sim, read it, throttle, hand messages to the transport.

``Runner.step(now)`` does one iteration and returns the messages it produced, so
the same code runs live (a thread that sleeps between polls), in replay mode,
and in virtual time for exports and tests. While no sim runs it probes each
adapter every ``probe_s`` seconds and sleeps in between: the gaming PC pays
almost nothing while the bridge waits.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from pixelhub_bridge import __version__
from pixelhub_bridge.protocol import Sample, Sequencer
from pixelhub_bridge.sources.base import SimSource, SourceLostError
from pixelhub_bridge.throttle import Rates, Throttle

log = logging.getLogger(__name__)

IDLE_POLL_S = 0.5
PROBE_S = 5.0


@dataclass
class Runner:
    sources: Sequence[SimSource]
    rates: Rates = field(default_factory=Rates)
    probe_s: float = PROBE_S
    sequencer: Sequencer = field(default_factory=Sequencer)
    attached: SimSource | None = None
    _throttle: Throttle = field(init=False)
    _next_probe: float = 0.0
    reads: int = 0

    def __post_init__(self) -> None:
        self._throttle = Throttle(self.rates)

    @property
    def interval(self) -> float:
        """How long to sleep before the next ``step``."""
        return self.attached.poll_interval if self.attached is not None else IDLE_POLL_S

    def step(self, now: float) -> list[dict[str, Any]]:
        samples: list[Sample] = []
        if self.attached is None and now >= self._next_probe:
            self._next_probe = now + self.probe_s
            for source in self.sources:
                ok, _why = source.available()
                if ok and source.open():
                    self.attached = source
                    self._throttle.forget(source.sim)
                    break
        attached = self.attached
        if attached is not None:
            source = attached
            try:
                read = source.read(now)
                self.reads += 1
            except SourceLostError as exc:
                log.info("%s: %s", source.sim, exc)
                source.close()
                self.attached = None
                self._throttle.forget(source.sim)
                self._next_probe = now + self.probe_s
                samples.append(self._status(source, now, connected=False, detail=str(exc)))
            else:
                samples.append(self._status(source, now, connected=True))
                samples.extend(read)
        return [self.sequencer.envelope(s) for s in samples if self._throttle.admit(s)]

    def _status(
        self, source: SimSource, now: float, *, connected: bool, detail: str | None = None
    ) -> Sample:
        data: dict[str, Any] = {
            "connected": connected,
            "bridge_version": __version__,
            "sim_version": source.version(),
        }
        if detail:
            data["detail"] = detail[:200]
        return Sample(source.sim, "status", data, now)

    def close(self) -> None:
        if self.attached is not None:
            self.attached.close()
            self.attached = None


def run_thread(
    runner: Runner,
    offer: Callable[[dict[str, Any]], None],
    stop: threading.Event,
    clock: Callable[[], float] = time.time,
) -> None:
    """The live poll loop (in its own thread: SDK calls may block for a few ms)."""
    try:
        while not stop.is_set():
            started = time.monotonic()
            try:
                for message in runner.step(clock()):
                    offer(message)
            except Exception:
                log.exception("poll failed; detaching")
                runner.close()
            elapsed = time.monotonic() - started
            stop.wait(max(0.005, runner.interval - elapsed))
    finally:
        runner.close()
