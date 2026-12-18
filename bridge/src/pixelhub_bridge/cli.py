"""``pixelhub-sim-bridge``: setup, run, replay, export, check."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import logging.handlers
import sys
import threading
import time
from pathlib import Path
from typing import Any

from pixelhub_bridge import __version__, discovery
from pixelhub_bridge.config import BridgeConfig, config_dir, default_path
from pixelhub_bridge.replay import SIMS, export, replay_runner, write_recording
from pixelhub_bridge.runner import Runner, run_thread
from pixelhub_bridge.sources.base import SimSource
from pixelhub_bridge.sources.forza import ForzaSource
from pixelhub_bridge.sources.iracing import IRacingSource
from pixelhub_bridge.sources.msfs import MsfsSource
from pixelhub_bridge.throttle import Rates
from pixelhub_bridge.transport import Transport, server_info

log = logging.getLogger("pixelhub_bridge")


def setup_logging(log_file: Path | None, *, verbose: bool = False) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.handlers.RotatingFileHandler(
                log_file, maxBytes=1_000_000, backupCount=2, encoding="utf-8"
            )
        )
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


def sources_for(config: BridgeConfig) -> list[SimSource]:
    sources: list[SimSource] = []
    if "iracing" in config.sims:
        sources.append(IRacingSource())
    if "msfs" in config.sims:
        sources.append(MsfsSource(dll=config.simconnect_dll))
    if "forza" in config.sims:
        sources.append(ForzaSource())
    return sources


async def _serve(runner: Runner, transport: Transport, clock: Any = time.time) -> None:  # noqa: ANN401
    stop = threading.Event()
    sender = asyncio.create_task(transport.run())
    poller = asyncio.create_task(
        asyncio.to_thread(run_thread, runner, transport.offer, stop, clock)
    )
    try:
        await asyncio.wait({sender, poller}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        stop.set()
        transport.stop()
        for task in (sender, poller):
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(task, timeout=5)


def cmd_run(args: argparse.Namespace) -> int:
    path = Path(args.config) if args.config else default_path()
    if not path.is_file():
        print(f"No configuration at {path}. Run `pixelhub-sim-bridge setup` first.")
        return 2
    config = BridgeConfig.load(path)
    if problems := config.validate():
        print("Configuration problems:\n  " + "\n  ".join(problems))
        return 2
    setup_logging(
        Path(config.log_file) if config.log_file else config_dir() / "bridge.log",
        verbose=args.verbose,
    )
    log.info(
        "PixelHub Sim Bridge %s -> %s (%s)", __version__, config.server_url, ", ".join(config.sims)
    )
    for source in sources_for(config):
        ok, why = source.available()
        log.info("%s: %s", source.sim, why if ok else f"unavailable ({why})")
    runner = Runner(sources_for(config), config.rates())
    transport = Transport(config.server_url, config.token, mode=config.transport)  # type: ignore[arg-type]
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_serve(runner, transport))
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    setup_logging(None, verbose=args.verbose)
    rates = Rates(telemetry_hz=args.telemetry_hz, standings_hz=args.standings_hz)
    start = time.monotonic()

    def clock() -> float:
        return float((time.monotonic() - start) * args.speed)

    if args.stdout:
        while True:
            runner, duration = replay_runner(args.sim, clock, rates)
            while clock() <= duration + 1:
                for message in runner.step(clock()):
                    print(json.dumps(message, separators=(",", ":")), flush=True)
                time.sleep(runner.interval / args.speed)
            if not args.loop:
                return 0
            start = time.monotonic()
    config = _replay_target(args)
    if config is None:
        return 2
    runner, duration = replay_runner(args.sim, clock, rates)
    transport = Transport(config.server_url, config.token, mode=config.transport)  # type: ignore[arg-type]
    log.info(
        "replaying the synthetic %s recording (%.0f s at %.1fx) to %s",
        args.sim,
        duration,
        args.speed,
        config.server_url,
    )
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_replay(runner, transport, clock, duration))
    return 0


async def _replay(runner: Runner, transport: Transport, clock: Any, duration: float) -> None:  # noqa: ANN401
    sender = asyncio.create_task(transport.run())
    try:
        while clock() <= duration + 1:
            for message in runner.step(clock()):
                transport.offer(message)
            await asyncio.sleep(runner.interval)
        await asyncio.sleep(1.0)
    finally:
        transport.stop()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await asyncio.wait_for(sender, timeout=5)


def _replay_target(args: argparse.Namespace) -> BridgeConfig | None:
    config = BridgeConfig()
    path = Path(args.config) if args.config else default_path()
    if path.is_file():
        config = BridgeConfig.load(path)
    config.server_url = args.server or config.server_url
    config.token = args.token or config.token
    if problems := [p for p in config.validate() if "server_url" in p or "token" in p]:
        print("Give --server and --token, run setup, or use --stdout:\n  " + "\n  ".join(problems))
        return None
    return config


def cmd_export(args: argparse.Namespace) -> int:
    rates = Rates(telemetry_hz=args.telemetry_hz, standings_hz=args.standings_hz)
    messages = export(args.sim, rates)
    write_recording(messages, Path(args.out))
    print(f"wrote {len(messages)} messages to {args.out}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    path = Path(args.config) if args.config else default_path()
    print(f"PixelHub Sim Bridge {__version__}")
    config = BridgeConfig.load(path) if path.is_file() else BridgeConfig()
    print(f"config: {path} ({'found' if path.is_file() else 'missing'})")
    for problem in config.validate():
        print(f"  ! {problem}")
    for source in sources_for(config) or [IRacingSource(), MsfsSource()]:
        ok, why = source.available()
        print(f"{source.sim}: {'ok' if ok else 'unavailable'} ({why})")
    if config.server_url:
        try:
            info = server_info(config.server_url)
            print(f"server: PixelHub {info.get('version')} (protocol {info.get('protocol')})")
        except (OSError, ValueError) as exc:
            print(f"server: not reachable ({exc})")
    print(f"mDNS discovery: {'available' if discovery.available() else 'not installed'}")
    return 0


def cmd_setup(args: argparse.Namespace) -> int:
    path = Path(args.config) if args.config else default_path()
    config = BridgeConfig.load(path) if path.is_file() else BridgeConfig()
    print("PixelHub Sim Bridge setup\n")
    servers = discovery.discover() if discovery.available() else []
    if servers:
        print("Found PixelHub on your network:")
        for i, url in enumerate(servers, 1):
            print(f"  {i}. {url}")
    url = input(
        f"Server address [{config.server_url or (servers[0] if servers else '')}]: "
    ).strip()
    if url.isdigit() and servers and 1 <= int(url) <= len(servers):
        url = servers[int(url) - 1]
    config.server_url = (url or config.server_url or (servers[0] if servers else "")).rstrip("/")
    if config.server_url and "://" not in config.server_url:
        config.server_url = "http://" + config.server_url
    try:
        info = server_info(config.server_url)
        print(f"  OK: PixelHub {info.get('version')}")
    except (OSError, ValueError) as exc:
        print(f"  Could not reach it ({exc}); saving anyway.")
    print("\nIn PixelHub open Settings > Sim bridge > New bridge token, and paste it here.")
    token = input("Bridge token: ").strip()
    config.token = token or config.token
    print("Choose iracing, msfs or forza, separated by commas.")
    print(
        "For forza, send Forza Motorsport (2023) Dash UDP to 127.0.0.1:5300 directly or via SimHub."
    )
    sims = input(f"Simulators to watch [{','.join(config.sims)}]: ").strip()
    if sims:
        config.sims = [s.strip() for s in sims.split(",") if s.strip()]
    if problems := config.validate():
        print("Not saved:\n  " + "\n  ".join(problems))
        return 2
    config.save(path)
    print(f"\nSaved {path}. Start the bridge with `pixelhub-sim-bridge run`.")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pixelhub-sim-bridge", description=__doc__)
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--config", help="config file (default: per-user config folder)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="command")
    sub.add_parser("run", help="stream telemetry (the default)")
    sub.add_parser("setup", help="first-run setup: server address and token")
    sub.add_parser("check", help="what works here: config, adapters, server")
    replay = sub.add_parser("replay", help="play a synthetic session (works on any OS)")
    export_p = sub.add_parser("export", help="write a synthetic session as a recording")
    for cmd in (replay, export_p):
        cmd.add_argument("--sim", choices=SIMS, required=True)
        cmd.add_argument("--telemetry-hz", type=float, default=15.0)
        cmd.add_argument("--standings-hz", type=float, default=1.0)
    replay.add_argument("--speed", type=float, default=1.0)
    replay.add_argument("--loop", action="store_true")
    replay.add_argument("--stdout", action="store_true", help="print messages, send nothing")
    replay.add_argument("--server")
    replay.add_argument("--token")
    export_p.add_argument("--out", required=True)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    commands = {
        "run": cmd_run,
        "setup": cmd_setup,
        "check": cmd_check,
        "replay": cmd_replay,
        "export": cmd_export,
        None: cmd_run,
    }
    return commands[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
