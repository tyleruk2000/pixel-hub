"""The ``pixelhub`` command line."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import datetime
from pathlib import Path

from pixelhub import __version__
from pixelhub.config import MAX_DISPLAY_SIZE, MIN_DISPLAY_SIZE, ConfigError, Settings, load_settings
from pixelhub.registry import PluginError, UnknownAppError

EXIT_OK = 0
EXIT_RENDER_FAILED = 1
EXIT_USAGE = 2


def _aware_datetime(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an ISO 8601 time: {value!r}") from exc
    if parsed.tzinfo is None:
        raise argparse.ArgumentTypeError(f"time needs a UTC offset or 'Z': {value!r}")
    return parsed


def _display_size(value: str) -> int:
    try:
        size = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an integer: {value!r}") from exc
    if not MIN_DISPLAY_SIZE <= size <= MAX_DISPLAY_SIZE:
        raise argparse.ArgumentTypeError(f"must be {MIN_DISPLAY_SIZE}..{MAX_DISPLAY_SIZE}")
    return size


def _port(value: str) -> int:
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an integer: {value!r}") from exc
    if not 1 <= port <= 65535:  # noqa: PLR2004
        raise argparse.ArgumentTypeError("must be 1..65535")
    return port


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pixelhub", description=__doc__)
    parser.add_argument("--version", action="version", version=f"pixelhub {__version__}")
    parser.add_argument(
        "--log-level", default="info", choices=["debug", "info", "warning", "error"]
    )
    commands = parser.add_subparsers(dest="command", required=True)

    def with_config(sub: argparse.ArgumentParser) -> None:
        sub.add_argument(
            "--config",
            type=Path,
            help="TOML config file (default: $PIXELHUB_CONFIG, else ./pixelhub.toml if present)",
        )

    run = commands.add_parser("run", help="serve the API, WebSocket stream and web UI")
    with_config(run)
    run.add_argument("--host", help="bind address (overrides config)")
    run.add_argument("--port", type=_port, help="TCP port (overrides config)")
    run.set_defaults(handler=_run)

    render = commands.add_parser("render", help="render one frame of an app to a PNG file")
    with_config(render)
    render.add_argument("--app", required=True, help="app id, e.g. clock")
    render.add_argument("--out", type=Path, required=True, help="PNG file to write")
    render.add_argument("--at", type=_aware_datetime, help="ISO 8601 time with offset to render")
    render.add_argument("--width", type=_display_size, help="default: display.width")
    render.add_argument("--height", type=_display_size, help="default: display.height")
    render.set_defaults(handler=_render)

    apps = commands.add_parser("apps", help="list installed apps")
    with_config(apps)
    apps.set_defaults(handler=_apps)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    try:
        code: int = args.handler(args)
    except (ConfigError, PluginError) as exc:
        print(f"pixelhub: {exc}", file=sys.stderr)
        return EXIT_USAGE
    return code


def _run(args: argparse.Namespace) -> int:
    import uvicorn  # noqa: PLC0415 - keep `render`/`apps` start-up light

    from pixelhub.api import create_app  # noqa: PLC0415

    settings = load_settings(args.config)
    server = settings.server.model_copy(
        update={k: v for k, v in (("host", args.host), ("port", args.port)) if v is not None}
    )
    settings = settings.model_copy(update={"server": server})
    app = create_app(settings)
    config = uvicorn.Config(
        app,
        host=server.host,
        port=server.port,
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
    from pixelhub.displays import HeadlessDisplay  # noqa: PLC0415
    from pixelhub.engine import Engine, UnsupportedGeometryError  # noqa: PLC0415
    from pixelhub.registry import build_registry  # noqa: PLC0415

    settings: Settings = load_settings(args.config)
    registry = build_registry(settings, BUILTIN_APPS)
    at: datetime | None = args.at or settings.fixed_time
    clock = FixedClock(at) if at is not None else SystemClock()
    width = args.width or settings.display.width
    height = args.height or settings.display.height

    async def render_once() -> bool:
        engine = Engine(registry, clock=clock, brightness=settings.display.brightness)
        try:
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

    settings = load_settings(args.config)
    registry = build_registry(settings, BUILTIN_APPS)
    for app in registry:
        m = app.manifest
        default = " (default)" if m.id == settings.default_app else ""
        print(f"{m.id:<16} {m.version:<8} {m.name}{default}  [{app.source}]")
    for problem in registry.problems:
        print(f"skipped {problem.source}: {problem.message}", file=sys.stderr)
    return EXIT_OK
