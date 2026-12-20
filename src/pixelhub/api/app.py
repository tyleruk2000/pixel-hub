"""The FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from pixelhub import __version__
from pixelhub.api import bridge, device, device_ws, ws
from pixelhub.api.frontend import DEFAULT_STATIC_DIR, frontend_router
from pixelhub.api.limits import BodySizeLimit
from pixelhub.api.routes import (
    apps,
    automation,
    dashboards,
    fleet,
    hooks,
    integrations,
    manage,
    network,
    panel,
    providers,
    public,
    push,
    session,
    settings,
    simbridge,
    studio,
    targets,
    wrapped,
)
from pixelhub.apps import BUILTIN_APPS
from pixelhub.clock import Clock, FixedClock, SystemClock
from pixelhub.core.devices import DeviceNotFoundError
from pixelhub.core.hub import ConfigInvalidError, SettingsError, open_hub
from pixelhub.devices.protocol import ProtocolError
from pixelhub.registry import UnknownAppError
from pixelhub.store import StoreError

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterable
    from pathlib import Path

    from pixelhub.config import BootConfig
    from pixelhub.sdk import AppPlugin

log = logging.getLogger(__name__)


def clock_for(boot: BootConfig) -> Clock:
    if boot.fixed_time is not None:
        log.warning("clock frozen at %s (PIXELHUB_FIXED_TIME is for tests)", boot.fixed_time)
        return FixedClock(boot.fixed_time)
    return SystemClock()


async def _config_invalid(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ConfigInvalidError)  # noqa: S101 - registered for this type
    return JSONResponse({"detail": exc.errors}, status_code=422)


async def _settings_error(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=422)


async def _unknown_app(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=404)


async def _no_target(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": f"no display {exc}"}, status_code=404)


async def _store_error(_: Request, exc: Exception) -> JSONResponse:
    log.error("storage error: %s", exc)
    return JSONResponse({"detail": f"storage error: {exc}"}, status_code=503)


def create_app(
    boot: BootConfig,
    *,
    builtins: Iterable[type[AppPlugin[Any]]] = BUILTIN_APPS,
    clock: Clock | None = None,
    static_dir: Path = DEFAULT_STATIC_DIR,
) -> FastAPI:
    """Build the app. The store and plugins load eagerly so problems surface before serving."""
    hub = open_hub(boot, builtins=builtins, clock=clock or clock_for(boot))

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.hub = hub
        await hub.start()
        try:
            yield
        finally:
            await hub.stop()

    app = FastAPI(
        title="PixelHub",
        version=__version__,
        summary="Local-first LED matrix display platform. See docs/api.md.",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.hub = hub  # also set before serving: the CLI starts the LED panel driver first
    app.add_middleware(BodySizeLimit)
    app.add_exception_handler(ConfigInvalidError, _config_invalid)
    app.add_exception_handler(SettingsError, _settings_error)
    app.add_exception_handler(StoreError, _store_error)
    app.add_exception_handler(UnknownAppError, _unknown_app)
    app.add_exception_handler(DeviceNotFoundError, _no_target)
    app.add_exception_handler(ProtocolError, device.protocol_error)
    for router in (
        public.router,
        session.router,
        apps.router,
        manage.router,
        automation.router,
        panel.router,
        providers.router,
        settings.router,
        network.router,
        integrations.router,
        hooks.router,
        push.router,
        simbridge.router,
        bridge.router,
        fleet.router,
        studio.router,
        targets.router,
        wrapped.router,
        device.router,
        dashboards.manage,
        dashboards.display,
        dashboards.stream,
    ):
        app.include_router(router)
    app.include_router(ws.router)
    app.include_router(device_ws.router)
    app.state.local_flasher = all(
        (static_dir / "flasher" / name).is_file() for name in ("index.html", "boards.json")
    )
    app.include_router(frontend_router(static_dir))
    return app
