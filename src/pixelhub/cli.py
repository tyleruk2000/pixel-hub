"""The ``pixelhub`` command line.

Only boot options are given here (``--host``, ``--port``, ``--data-dir`` or their
``PIXELHUB_*`` variables); everything else is configured in the web UI.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import datetime
from pathlib import Path

from pixelhub import __version__
from pixelhub.config import (
    ConfigError,
    parse_aware_datetime,
    parse_port,
    resolve_boot_config,
)
from pixelhub.registry import PluginError, UnknownAppError
from pixelhub.settings import MAX_DISPLAY_SIZE, MIN_DISPLAY_SIZE
from pixelhub.store import StoreError

EXIT_OK = 0
EXIT_RENDER_FAILED = 1
EXIT_USAGE = 2


def _port_arg(value: str) -> int:
    try:
        return parse_port(value)
    except ConfigError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _time_arg(value: str) -> datetime:
    try:
        return parse_aware_datetime(value)
    except ConfigError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _display_size(value: str) -> int:
    try:
        size = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an integer: {value!r}") from exc
    if not MIN_DISPLAY_SIZE <= size <= MAX_DISPLAY_SIZE:
        raise argparse.ArgumentTypeError(f"must be {MIN_DISPLAY_SIZE}..{MAX_DISPLAY_SIZE}")
    return size


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pixelhub", description=__doc__)
    parser.add_argument("--version", action="version", version=f"pixelhub {__version__}")
    parser.add_argument(
        "--log-level", default="info", choices=["debug", "info", "warning", "error"]
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        help="where settings, credentials and plugins live "
        "(default: $PIXELHUB_DATA_DIR, else the per-user data directory)",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="serve the web UI, API and display stream")
    run.add_argument("--host", help="bind address (default: $PIXELHUB_HOST, else 127.0.0.1)")
    run.add_argument("--port", type=_port_arg, help="TCP port (default: $PIXELHUB_PORT, else 8080)")
    run.set_defaults(handler=_run)

    render = commands.add_parser(
        "render", help="render one frame of an app, with its saved settings, to a PNG file"
    )
    render.add_argument("--app", required=True, help="app id, e.g. clock")
    render.add_argument("--out", type=Path, required=True, help="PNG file to write")
    render.add_argument("--at", type=_time_arg, help="ISO 8601 time with offset to render")
    render.add_argument("--width", type=_display_size, help="default: the display's upright width")
    render.add_argument("--height", type=_display_size, help="default: its upright height")
    render.set_defaults(handler=_render)

    apps = commands.add_parser("apps", help="list installed apps")
    apps.set_defaults(handler=_apps)

    reset = commands.add_parser(
        "reset-password",
        help="forget the admin password and sessions; the next start shows a new setup code",
    )
    reset.set_defaults(handler=_reset_password)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    try:
        code: int = args.handler(args)
    except (ConfigError, PluginError, StoreError) as exc:
        print(f"pixelhub: {exc}", file=sys.stderr)
        return EXIT_USAGE
    return code


def _run(args: argparse.Namespace) -> int:
    import uvicorn  # noqa: PLC0415 - keep the other commands' start-up light

    from pixelhub.api import create_app  # noqa: PLC0415

    boot = resolve_boot_config(host=args.host, port=args.port, data_dir=args.data_dir)
    app = create_app(boot)
    config = uvicorn.Config(
        app,
        host=boot.host,
        port=boot.port,
        ws="wsproto",
        log_level=args.log_level,
        lifespan="on",
    )
    # uvicorn handles SIGINT/SIGTERM: stops accepting, closes connections, runs lifespan shutdown.
    uvicorn.Server(config).run()
    return EXIT_OK


def _render(args: argparse.Namespace) -> int:
    from pixelhub.apps import BUILTIN_APPS  # noqa: PLC0415
    from pixelhub.clock import FixedClock, SystemClock  # noqa: PLC0415
    from pixelhub.core.hub import load_setting, preferences_from  # noqa: PLC0415
    from pixelhub.displays import HeadlessDisplay  # noqa: PLC0415
    from pixelhub.engine import Engine, UnsupportedGeometryError  # noqa: PLC0415
    from pixelhub.registry import build_registry  # noqa: PLC0415
    from pixelhub.settings import DisplaySettings, GeneralSettings  # noqa: PLC0415
    from pixelhub.store import Store  # noqa: PLC0415

    boot = resolve_boot_config(data_dir=args.data_dir)
    store = Store.open(boot.data_dir)
    try:
        stored = store.settings()
        configs = {app_id: record.config for app_id, record in store.apps().items()}
    finally:
        store.close()
    display = load_setting(stored, "display", DisplaySettings)
    general = load_setting(stored, "general", GeneralSettings)
    registry = build_registry(BUILTIN_APPS, plugin_dir=boot.plugin_dir, configs=configs)
    at: datetime | None = args.at or boot.fixed_time
    clock = FixedClock(at) if at is not None else SystemClock()
    logical_width, logical_height = display.logical_size
    width = args.width or logical_width
    height = args.height or logical_height

    async def render_once() -> bool:
        engine = Engine(
            registry,
            clock=clock,
            brightness=display.brightness,
            preferences=preferences_from(general),
        )
        try:
            registry.get(args.app)
            frame = await engine.snapshot(args.app, width, height)
        finally:
            await engine.shutdown()
        HeadlessDisplay(args.out, width, height).submit(frame)
        return not frame.error

    try:
        ok = asyncio.run(render_once())
    except (UnknownAppError, UnsupportedGeometryError) as exc:
        print(f"pixelhub: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if not ok:
        print(
            f"pixelhub: app {args.app!r} failed; wrote an error card to {args.out}", file=sys.stderr
        )
        return EXIT_RENDER_FAILED
    print(f"wrote {args.out} ({width}x{height}, {args.app})")
    return EXIT_OK


def _apps(args: argparse.Namespace) -> int:
    from pixelhub.apps import BUILTIN_APPS  # noqa: PLC0415
    from pixelhub.registry import build_registry  # noqa: PLC0415
    from pixelhub.store import Store  # noqa: PLC0415

    boot = resolve_boot_config(data_dir=args.data_dir)
    store = Store.open(boot.data_dir)
    try:
        records = store.apps()
    finally:
        store.close()
    configs = {app_id: record.config for app_id, record in records.items()}
    registry = build_registry(BUILTIN_APPS, plugin_dir=boot.plugin_dir, configs=configs)
    for app in registry:
        m = app.manifest
        record = records.get(m.id)
        state = "enabled" if record is None or record.enabled else "disabled"
        print(f"{m.id:<16} {m.version:<8} {state:<9} {m.name}  [{app.source}]")
    for problem in registry.problems:
        print(f"problem {problem.source}: {problem.message}", file=sys.stderr)
    return EXIT_OK


def _reset_password(args: argparse.Namespace) -> int:
    from pixelhub.store import Store  # noqa: PLC0415

    boot = resolve_boot_config(data_dir=args.data_dir)
    store = Store.open(boot.data_dir)
    try:
        store.clear_admin()
    finally:
        store.close()
    print(
        f"admin password and sessions cleared in {boot.data_dir}; restart PixelHub and "
        "complete setup with the new code it shows"
    )
    return EXIT_OK
