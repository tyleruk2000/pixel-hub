"""Unauthenticated, strictly read-only endpoints used by display clients."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response

from pixelhub import __version__
from pixelhub.api.deps import HubDep, is_authenticated
from pixelhub.api.schemas import DisplayOut, HealthBrief, HealthOut, PluginProblemOut
from pixelhub.displays import to_panel
from pixelhub.engine import EngineClosedError, UnsupportedGeometryError
from pixelhub.registry import UnknownAppError
from pixelhub.sdk import HealthState

router = APIRouter(prefix="/api", tags=["display (public)"])


@router.get("/health")
def health(request: Request, hub: HubDep) -> HealthOut | HealthBrief:
    """Liveness. Anonymous callers get status and version only."""
    apps = {app_id: hub.engine.health(app_id) for app_id in hub.registry.apps}
    problems = [PluginProblemOut(source=p.source, message=p.message) for p in hub.registry.problems]
    provider_errors = hub.provider_problems()
    healthy = (
        not problems
        and not provider_errors
        and all(h.status is HealthState.OK for h in apps.values())
    )
    status: Literal["ok", "degraded"] = "ok" if healthy else "degraded"
    if not is_authenticated(request, hub):
        return HealthBrief(status=status, version=__version__)
    return HealthOut(
        status=status,
        version=__version__,
        apps=apps,
        problems=problems,
        provider_errors=provider_errors,
    )


@router.get("/display")
def display(hub: HubDep) -> DisplayOut:
    d = hub.display_settings
    state = hub.display.value
    return DisplayOut(
        width=d.width,
        height=d.height,
        rotation=d.rotation,
        brightness=d.brightness,
        logical_width=state.width,
        logical_height=state.height,
        active_app=state.app,
    )


@router.get(
    "/display/frame.png",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}},
)
async def frame_png(
    hub: HubDep,
    app: str | None = Query(default=None, description="App id; default: what the display shows"),
    orientation: Literal["upright", "panel"] = Query(
        default="upright", description="'panel' turns the frame as a rotated panel receives it"
    ),
) -> Response:
    state = hub.display.value
    if app is not None and app not in hub.registry.apps:
        raise HTTPException(status_code=404, detail=f"unknown app {app!r}")
    app_id = app or state.app
    try:
        frame = await hub.engine.snapshot(app_id, state.width, state.height)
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
    if orientation == "panel":
        frame = to_panel(frame, hub.display_settings.rotation)
    return Response(frame.to_png(), media_type="image/png", headers={"Cache-Control": "no-store"})
