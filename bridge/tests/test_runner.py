from __future__ import annotations

import threading
from typing import Any

from pixelhub_bridge.protocol import Sample
from pixelhub_bridge.runner import Runner, run_thread
from pixelhub_bridge.sources.base import SourceLostError


class FlakySource:
    sim = "iracing"
    poll_interval = 0.05

    def __init__(self) -> None:
        self.running = False
        self.opens = 0
        self.probes = 0

    def available(self) -> tuple[bool, str]:
        return True, "test"

    def open(self) -> bool:
        self.probes += 1
        if self.running:
            self.opens += 1
        return self.running

    def read(self, now: float) -> list[Sample]:
        if not self.running:
            raise SourceLostError("closed")
        return [Sample(self.sim, "telemetry", {"speed_mps": 1.0, "gear": 1, "rpm": now}, now)]

    def close(self) -> None:
        pass

    def version(self) -> str | None:
        return "1.0"


def test_probes_politely_then_attaches_detaches_and_reattaches() -> None:
    source = FlakySource()
    runner = Runner([source], probe_s=5.0)
    assert runner.step(0.0) == [] and runner.interval == 0.5
    for t in range(1, 5):
        runner.step(float(t))
    assert source.probes == 1  # once per 5 s while nothing runs
    source.running = True
    messages = runner.step(5.0)
    assert [m["kind"] for m in messages] == ["status", "telemetry"]
    assert messages[0]["data"]["connected"] is True and runner.interval == 0.05
    source.running = False
    lost = runner.step(5.1)
    assert [(m["kind"], m["data"]["connected"]) for m in lost] == [("status", False)]
    assert runner.step(6.0) == []  # waits for the next probe
    source.running = True
    assert [m["kind"] for m in runner.step(10.2)] == ["status", "telemetry"]
    assert [m["seq"] for m in messages + lost] == [0, 1, 2]


def test_the_live_loop_sleeps_between_polls_and_stops() -> None:
    source = FlakySource()
    source.running = True
    runner = Runner([source])
    got: list[dict[str, Any]] = []
    stop = threading.Event()
    thread = threading.Thread(target=run_thread, args=(runner, got.append, stop))
    thread.start()
    stop.wait(0.5)
    stop.set()
    thread.join(2)
    assert not thread.is_alive()
    assert 4 <= runner.reads <= 12  # about 20 Hz, not a busy loop
    assert got[0]["kind"] == "status"
