"""The ``pixelhub`` command line.

Only boot options are given here (``--host``, ``--port``, ``--data-dir`` or their
``PIXELHUB_*`` variables); everything else is configured in the web UI.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import sys
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from pixelhub import __version__
from pixelhub.config import (
    ConfigError,
    parse_aware_datetime,
    parse_port,
    resolve_boot_config,
)
from pixelhub.devices.cli import add_parser as add_virtual_device_parser
from pixelhub.privileges import PrivilegeError, ServiceUser, acting_as, drop_to, lookup_user
from pixelhub.registry import PluginError, UnknownAppError
from pixelhub.settings import MAX_DISPLAY_SIZE, MIN_DISPLAY_SIZE
from pixelhub.store import StoreError

if TYPE_CHECKING:
    import uvicorn

    from pixelhub.core.hub import Hub
    from pixelhub.engine import Engine, Frame
    from pixelhub.providers import ProviderManager

RENDER_DATA_TIMEOUT = 15.0
"""Seconds ``pixelhub render`` waits for an app's data providers."""
EXIT_OK = 0
EXIT_RENDER_FAILED = 1
EXIT_USAGE = 2
EXIT_RESTART = 75
"""Asked to restart from the web UI; the systemd unit restarts on it (RestartForceExitStatus),
a container's restart policy on any exit."""
PRIVILEGED_PORTS = 1024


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
    run.add_argument(
        "--user",
        help="when started as root: start the LED panel driver, then run as this user "
        "(the systemd service passes --user pixelhub)",
    )
    run.add_argument(
        "--allow-root",
        action="store_true",
        help="allow the LED panel driver to start while staying root (not recommended)",
    )
    run.set_defaults(handler=_run)

    render = commands.add_parser(
        "render", help="render one frame of an app, with its saved settings, to a PNG file"
    )
    render.add_argument("--app", required=True, help="app id, e.g. clock")
    render.add_argument("--out", type=Path, required=True, help="PNG file to write")
    render.add_argument(
        "--simulate",
        action="store_true",
        help="use simulated data for every data provider (no network access)",
    )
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

    add_virtual_device_parser(commands)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    try:
        code: int = args.handler(args)
    except (ConfigError, PluginError, PrivilegeError, StoreError) as exc:
        print(f"pixelhub: {exc}", file=sys.stderr)
        return EXIT_USAGE
    return code


def _service_user(args: argparse.Namespace) -> ServiceUser | None:
    """The user to drop to after starting the panel driver, or None to stay as we are."""
    user = lookup_user(args.user) if args.user else None
    if os.geteuid() != 0:
        if user is not None and user.uid != os.geteuid():
            raise PrivilegeError(f"--user {user.name} needs PixelHub to be started as root")
        return None
    return user


def _start_panel(hub: Hub, user: ServiceUser | None, *, allow_root: bool) -> None:
    """Start the LED panel driver, unless that would leave us running as root unasked."""
    log = logging.getLogger(__name__)
    if user is None and os.geteuid() == 0 and not allow_root and hub.panel.settings.enabled:
        log.warning("not starting the LED panel driver as root without --user")
        hub.panel.refuse(
            "PixelHub was started as root without --user, so the driver was not started (it "
            "would keep the whole service running as root). Use the systemd service, which "
            "passes --user pixelhub, or start PixelHub with --allow-root."
        )
        return
    hub.panel.initialise()
    if user is not None:
        drop_to(user)
        log.info("running as %s from now on", user.name)
    elif os.geteuid() == 0 and hub.panel.settings.enabled:
        log.warning("running as root with the LED panel driver (--allow-root)")


def _run(args: argparse.Namespace) -> int:
    """Serve. Started as root with ``--user``: open the store as that user, bind the socket and
    start the LED panel driver as root, then drop to that user for good (``pixelhub.privileges``).
    """
    import uvicorn  # noqa: PLC0415 - keep the other commands' start-up light

    from pixelhub.api import create_app  # noqa: PLC0415
    from pixelhub.net import accesslog  # noqa: PLC0415
    from pixelhub.net.listener import TlsListener  # noqa: PLC0415

    boot = resolve_boot_config(host=args.host, port=args.port, data_dir=args.data_dir)
    user = _service_user(args)
    with acting_as(user) if user else nullcontext():
        app = create_app(boot)
    options = {
        "ws": "wsproto",
        # Device push streams (docs/display-protocol.md §6.8): ping every 20 s, close
        # sockets that do not answer within another 20 s.
        "ws_ping_interval": 20.0,
        "ws_ping_timeout": 20.0,
        "log_level": args.log_level,
    }
    config = uvicorn.Config(app, host=boot.host, port=boot.port, lifespan="on", **options)
    sock = config.bind_socket()
    hub: Hub = app.state.hub
    listener = TlsListener(app, boot.host, options)
    https = hub.https.settings
    if https.enabled and https.port < PRIVILEGED_PORTS and os.geteuid() == 0:
        listener.prebind(https.port)  # before privileges are dropped
    hub.https.listener = listener
    _start_panel(hub, user, allow_root=args.allow_root)
    accesslog.install()
    server = uvicorn.Server(config)
    restart = _RestartRequest(server)
    supervisor = restart_supervisor()
    if supervisor is not None:
        app.state.restart = restart
        app.state.restart_supervisor = supervisor
    # uvicorn handles SIGINT/SIGTERM: stops accepting, closes connections, runs lifespan
    # shutdown (which stops the HTTPS listener too).
    try:
        server.run(sockets=[sock])
    finally:
        listener.close_prebound()
    return EXIT_RESTART if restart.requested else EXIT_OK


def restart_supervisor() -> str | None:
    """What starts PixelHub again after ``EXIT_RESTART``: ``systemd`` (it sets
    ``INVOCATION_ID``), or ``container`` when PixelHub is PID 1 of a container (its
    restart policy, e.g. compose's ``restart: unless-stopped``, cannot be read from
    inside, so the UI says it relies on one). None: restart it yourself."""
    from pixelhub.net.address import in_container  # noqa: PLC0415

    if os.environ.get("INVOCATION_ID"):
        return "systemd"
    if os.getpid() == 1 and in_container():
        return "container"
    return None


class _RestartRequest:
    """Stops the server gracefully and remembers that a restart was asked for."""

    def __init__(self, server: uvicorn.Server) -> None:
        self._server = server
        self.requested = False

    def __call__(self) -> None:
        self.requested = True
        self._server.should_exit = True


def _render(args: argparse.Namespace) -> int:
    from pixelhub.apps import BUILTIN_APPS  # noqa: PLC0415
    from pixelhub.clock import FixedClock, SystemClock  # noqa: PLC0415
    from pixelhub.core.hub import load_setting, preferences_from  # noqa: PLC0415
    from pixelhub.displays import HeadlessDisplay  # noqa: PLC0415
    from pixelhub.engine import AppServices, Engine, UnsupportedGeometryError  # noqa: PLC0415
    from pixelhub.providers import ProviderManager  # noqa: PLC0415
    from pixelhub.registry import build_registry  # noqa: PLC0415
    from pixelhub.settings import DataSettings, DisplaySettings, GeneralSettings  # noqa: PLC0415
    from pixelhub.store import Store  # noqa: PLC0415

    boot = resolve_boot_config(data_dir=args.data_dir)
    store = Store.open(boot.data_dir)
    try:
        stored = store.settings()
        configs = {app_id: record.config for app_id, record in store.apps().items()}
        secrets = {s.name: store.secret(s.name) for s in store.secrets()}
    finally:
        store.close()
    display = load_setting(stored, "display", DisplaySettings)
    general = load_setting(stored, "general", GeneralSettings)
    data = load_setting(stored, "data", DataSettings)
    registry = build_registry(BUILTIN_APPS, plugin_dir=boot.plugin_dir, configs=configs)
    at: datetime | None = args.at or boot.fixed_time
    clock = FixedClock(at) if at is not None else SystemClock()
    providers = ProviderManager(clock=clock)
    if args.simulate:
        providers.set_simulation(True)
    else:
        providers.set_simulation(data.simulate, data.overrides())
    logical_width, logical_height = display.logical_size
    width = args.width or logical_width
    height = args.height or logical_height

    async def render_once() -> bool:
        engine = Engine(
            registry,
            clock=clock,
            brightness=display.brightness,
            preferences=preferences_from(general),
            services=AppServices(providers, secrets.get),
        )
        frame = await _render_with_data(engine, providers, args.app, width, height)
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


class _DiscardSink:
    def submit(self, frame: object) -> None:
        pass

    def close(self) -> None:
        pass


async def _render_with_data(
    engine: Engine, providers: ProviderManager, app_id: str, width: int, height: int
) -> Frame:
    """One frame, taken once the app's data providers have answered (or failed once)."""
    providers.start()
    try:
        engine.registry.get(app_id)
        async with engine.attached(app_id, width, height, _DiscardSink()):
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(RENDER_DATA_TIMEOUT):
                    # start() subscribes in the session task.
                    while not engine.is_running(app_id):  # noqa: ASYNC110 - one-shot CLI
                        await asyncio.sleep(0.01)
                await providers.wait_for_data(RENDER_DATA_TIMEOUT)
            await asyncio.sleep(0.1)  # let the re-render that new data asked for run
            return await engine.snapshot(app_id, width, height)
    finally:
        await engine.shutdown()
        await providers.aclose()
