"""Read-only REST endpoints under ``/api`` (ADR-8: no mutations in Phase 1)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Response

from pixelhub import __version__
from pixelhub.api.hub import HubDep
from pixelhub.api.schemas import (
    AppOut,
    AppStateOut,
    DisplayOut,
    HealthOut,
    PluginProblemOut,
)
from pixelhub.engine import EngineClosedError, UnsupportedGeometryError
from pixelhub.registry import BUILTIN_SOURCE, UnknownAppError
from pixelhub.sdk import HealthState

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


@router.get("/health")
def health(hub: HubDep) -> HealthOut:
    apps = {app.manifest.id: hub.engine.health(app.manifest.id) for app in hub.registry}
    problems = [PluginProblemOut(source=p.source, message=p.message) for p in hub.registry.problems]
    healthy = not problems and all(h.status is HealthState.OK for h in apps.values())
    return HealthOut(
        status="ok" if healthy else "degraded", version=__version__, apps=apps, problems=problems
    )


@router.get("/apps")
def list_apps(hub: HubDep) -> list[AppOut]:
    return [
        AppOut(
            manifest=app.manifest,
            source="builtin" if app.source == BUILTIN_SOURCE else "local",
            config_schema=app.config_schema(),
            health=hub.engine.health(app.manifest.id),
            running=hub.engine.is_running(app.manifest.id),
        )
        for app in hub.registry
    ]


@router.get("/apps/{app_id}/state")
def app_state(app_id: str, hub: HubDep) -> AppStateOut:
    try:
        app = hub.registry.get(app_id)
    except UnknownAppError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    try:
        state = app.plugin.state()
    except Exception as exc:
        log.exception("app %s raised in state()", app_id)
        raise HTTPException(status_code=500, detail=f"state() failed: {exc!r}") from exc
    return AppStateOut(app=app_id, running=hub.engine.is_running(app_id), state=state)


@router.get("/display")
def display(hub: HubDep) -> DisplayOut:
    d = hub.settings.display
    return DisplayOut(
        width=d.width, height=d.height, brightness=d.brightness, active_app=hub.active_app
    )


@router.get(
    "/display/frame.png",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}},
)
async def frame_png(
    hub: HubDep, app: str | None = Query(default=None, description="App id; default: active app")
) -> Response:
    app_id = app or hub.active_app
    d = hub.settings.display
    try:
        frame = await hub.engine.snapshot(app_id, d.width, d.height)
    except UnknownAppError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except UnsupportedGeometryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(
            status_code=504, detail=f"app {app_id!r} did not render in time"
        ) from exc
    except EngineClosedError as exc:
        raise HTTPException(status_code=503, detail="server is shutting down") from exc
    return Response(frame.to_png(), media_type="image/png", headers={"Cache-Control": "no-store"})
