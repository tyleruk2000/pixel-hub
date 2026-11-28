"""The FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from fastapi import FastAPI

from pixelhub import __version__
from pixelhub.api import rest, ws
from pixelhub.api.frontend import DEFAULT_STATIC_DIR, frontend_router
from pixelhub.api.hub import Hub
from pixelhub.apps import BUILTIN_APPS
from pixelhub.clock import Clock, FixedClock, SystemClock
from pixelhub.engine import Engine
from pixelhub.registry import AppRegistry, build_registry

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path

    from pixelhub.config import Settings

log = logging.getLogger(__name__)


def clock_for(settings: Settings) -> Clock:
    if settings.fixed_time is not None:
        log.warning("clock frozen at %s (fixed_time is for testing and demos)", settings.fixed_time)
        return FixedClock(settings.fixed_time)
    return SystemClock()


def create_app(
    settings: Settings,
    *,
    registry: AppRegistry | None = None,
    clock: Clock | None = None,
    static_dir: Path = DEFAULT_STATIC_DIR,
) -> FastAPI:
    """Build the app. The registry is built eagerly so bad config fails before serving."""
    registry = registry if registry is not None else build_registry(settings, BUILTIN_APPS)
    engine_clock = clock if clock is not None else clock_for(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = Engine(registry, clock=engine_clock, brightness=settings.display.brightness)
        app.state.hub = Hub(settings=settings, registry=registry, engine=engine)
        try:
            yield
        finally:
            await engine.shutdown()

    app = FastAPI(
        title="PixelHub",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.include_router(rest.router)
    app.include_router(ws.router)
    app.include_router(frontend_router(static_dir))
    return app
