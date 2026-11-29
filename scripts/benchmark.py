"""Measure PixelHub on the machine it runs on and print a Markdown report.

Usage: uv run python scripts/benchmark.py [--idle-seconds 10] [--renders 50]
       (on a Pi: /opt/pixelhub/venv/bin/python scripts/benchmark.py)

1. Start-up: launches ``pixelhub run`` on a free port with an empty data
   directory and times until ``/api/health`` answers and until the first frame
   of the main display can be fetched.
2. Memory and idle CPU of that process: RSS after start-up, then CPU time used
   over ``--idle-seconds`` with no display clients connected.
3. Render time: for every built-in app, in this process, the wall time of each
   ``render()`` call over ``--renders`` frames at the display size.

Data providers use their simulated sources unless ``--live`` is given, so a
run is repeatable and makes no network requests. Paste the output into
docs/benchmarks.md with a note of the hardware. The LED panel driver is not
involved: its cost can only be measured with a real panel attached.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import platform
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from contextlib import closing
from dataclasses import dataclass
from functools import wraps
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil

from pixelhub.apps import BUILTIN_APPS
from pixelhub.clock import SystemClock
from pixelhub.config import BootConfig
from pixelhub.core.hub import open_hub
from pixelhub.engine import EngineClosedError, Frame
from pixelhub.engine.session import MIN_RENDER_SPACING
from pixelhub.settings import DataSettings
from pixelhub.store import Store

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.engine import Engine

POLL = 0.02
START_TIMEOUT = 120.0
RENDER_TIMEOUT = 30.0
"""Seconds to wait for an app's first frame, and for its timed renders."""


@dataclass(frozen=True, slots=True)
class Startup:
    health_s: float
    first_frame_s: float
    rss_mb: float
    idle_cpu_percent: float
    idle_seconds: float
    rss_after_idle_mb: float


@dataclass(frozen=True, slots=True)
class RenderTiming:
    app: str
    count: int
    median_ms: float
    p95_ms: float
    max_ms: float
    note: str = ""


def _free_port() -> int:
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def _ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as response:  # noqa: S310 - our own localhost
            return bool(response.status == 200)  # noqa: PLR2004
    except OSError:
        return False


def _wait_for(url: str, started: float, process: subprocess.Popen[bytes]) -> float:
    while not _ok(url):
        if process.poll() is not None:
            raise SystemExit(f"pixelhub exited with {process.returncode} during start-up")
        if time.perf_counter() - started > START_TIMEOUT:
            raise SystemExit(f"no answer from {url} in {START_TIMEOUT:.0f} s")
        time.sleep(POLL)
    return time.perf_counter() - started


def _seed(data_dir: Path, *, live: bool) -> None:
    store = Store.open(data_dir)
    try:
        store.put_setting("data", DataSettings(simulate=not live).model_dump(mode="json"))
    finally:
        store.close()


def measure_startup(idle_seconds: float, *, live: bool) -> Startup:
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="pixelhub-bench-") as data_dir:
        _seed(Path(data_dir), live=live)
        env = {k: v for k, v in os.environ.items() if not k.startswith("PIXELHUB_")}
        env["PIXELHUB_DATA_DIR"] = data_dir
        command = [sys.executable, "-m", "pixelhub", "--log-level", "error", "run"]
        started = time.perf_counter()
        process = subprocess.Popen(  # noqa: S603 - fixed command line
            [*command, "--port", str(port)],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            health = _wait_for(f"{base}/api/health", started, process)
            first_frame = _wait_for(f"{base}/api/display/frame.png", started, process)
            proc = psutil.Process(process.pid)
            rss = proc.memory_info().rss
            before = proc.cpu_times()
            time.sleep(idle_seconds)
            after = proc.cpu_times()
            rss_idle = proc.memory_info().rss
        finally:
            process.terminate()
            process.wait(timeout=30)
    used = (after.user - before.user) + (after.system - before.system)
    return Startup(
        health_s=health,
        first_frame_s=first_frame,
        rss_mb=rss / 2**20,
        idle_cpu_percent=100 * used / idle_seconds,
        idle_seconds=idle_seconds,
        rss_after_idle_mb=rss_idle / 2**20,
    )


class _Sink:
    def __init__(self) -> None:
        self.frames = 0
        self.first = asyncio.Event()

    def submit(self, frame: Frame) -> None:
        del frame
        self.frames += 1
        self.first.set()

    def close(self) -> None:
        self.first.set()


def _timed(render: Callable[..., None], durations: list[float]) -> Callable[..., None]:
    @wraps(render)
    def wrapper(*args: Any, **kwargs: Any) -> None:  # noqa: ANN401 - passes through
        start = time.perf_counter()
        try:
            render(*args, **kwargs)
        finally:
            durations.append(time.perf_counter() - start)

    return wrapper


async def _time_app(
    engine: Engine, app_id: str, size: tuple[int, int], renders: int
) -> RenderTiming:
    app = engine.registry.get(app_id)
    durations: list[float] = []
    sink = _Sink()
    try:
        async with engine.attached(app_id, *size, sink):
            await asyncio.wait_for(sink.first.wait(), timeout=RENDER_TIMEOUT)
            plugin = app.plugin
            original = plugin.render
            plugin.render = _timed(original, durations)  # type: ignore[method-assign]
            try:
                session = engine.session(app_id, *size)
                spacing = MIN_RENDER_SPACING.total_seconds()
                deadline = time.perf_counter() + RENDER_TIMEOUT
                # An app that failed to start never calls render(): stop at the deadline.
                while len(durations) < renders and time.perf_counter() < deadline and session:
                    session.wake()
                    await asyncio.sleep(spacing)
            finally:
                plugin.render = original  # type: ignore[method-assign]
    except (TimeoutError, EngineClosedError) as exc:
        return RenderTiming(app_id, 0, 0, 0, 0, f"did not render: {exc!r}")
    health = engine.health(app_id)
    note = "" if health.status == "ok" else f"health {health.status}: {health.message or ''}"
    ms = sorted(d * 1000 for d in durations)
    p95 = ms[min(len(ms) - 1, round(0.95 * (len(ms) - 1)))] if ms else 0.0
    median = statistics.median(ms) if ms else 0.0
    return RenderTiming(app_id, len(ms), median, p95, max(ms, default=0.0), note.strip())


async def measure_renders(
    size: tuple[int, int], renders: int, *, live: bool
) -> list[RenderTiming]:
    """Through a real hub (fresh data directory), so apps get their usual services."""
    with tempfile.TemporaryDirectory(prefix="pixelhub-bench-") as data_dir:
        _seed(Path(data_dir), live=live)
        boot = BootConfig(data_dir=Path(data_dir))
        hub = open_hub(boot, builtins=BUILTIN_APPS, clock=SystemClock())
        await hub.start()
        try:
            apps = list(hub.registry.apps)
            return [await _time_app(hub.engine, app_id, size, renders) for app_id in apps]
        finally:
            await hub.stop()


def machine() -> str:
    try:
        model = Path("/proc/device-tree/model").read_text(encoding="utf-8").strip("\x00\n ")
    except OSError:
        model = ""
    memory = psutil.virtual_memory().total / 2**20
    cpu = model or platform.processor() or platform.machine()
    return (
        f"{cpu}; {psutil.cpu_count()} CPU(s); {memory:.0f} MB RAM; {platform.system()} "
        f"{platform.release()}; Python {platform.python_version()}"
    )


def report(
    startup: Startup, timings: list[RenderTiming], size: tuple[int, int], *, live: bool
) -> str:
    lines = [
        f"Machine: {machine()}",
        f"Data: {'live providers' if live else 'simulated providers'}",
        "",
        "| Measure | Value |",
        "|---|---|",
        f"| Start-up to `/api/health` | {startup.health_s:.2f} s |",
        f"| Start-up to first frame | {startup.first_frame_s:.2f} s |",
        f"| RSS after start-up | {startup.rss_mb:.1f} MB |",
        (
            f"| Idle CPU (no clients, {startup.idle_seconds:.0f} s) | "
            f"{startup.idle_cpu_percent:.1f} % of one core |"
        ),
        f"| RSS after idle period | {startup.rss_after_idle_mb:.1f} MB |",
        "",
        f"Render time per frame at {size[0]}x{size[1]} (`render()` only):",
        "",
        "| App | Frames | Median | p95 | Max | Note |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {t.app} | {t.count} | {t.median_ms:.2f} ms | {t.p95_ms:.2f} ms | "
        f"{t.max_ms:.2f} ms | {t.note} |"
        for t in timings
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--idle-seconds", type=float, default=10.0)
    parser.add_argument("--renders", type=int, default=50)
    parser.add_argument("--width", type=int, default=128)
    parser.add_argument("--height", type=int, default=64)
    parser.add_argument("--live", action="store_true", help="fetch real data (network)")
    args = parser.parse_args(argv)
    size = (args.width, args.height)
    startup = measure_startup(args.idle_seconds, live=args.live)
    timings = asyncio.run(measure_renders(size, args.renders, live=args.live))
    sys.stdout.write(report(startup, timings, size, live=args.live))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
