"""The app catalogue: config, enable/disable, actions, logs and state."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status

from pixelhub.api.deps import HubDep, csrf_guard, require_session
from pixelhub.api.schemas import (
    ActionOut,
    ActionResultOut,
    AppConfigIn,
    AppEnabledIn,
    AppOut,
    AppStateOut,
)
from pixelhub.core.applogs import LogLine
from pixelhub.core.errors import RateLimitedError
from pixelhub.core.hub import Hub
from pixelhub.engine import ActionUnavailableError, AppStartError, UnknownActionError
from pixelhub.registry import BUILTIN_SOURCE, InstalledApp, UnknownAppError
from pixelhub.samples import sample_png
from pixelhub.sdk import ActionError
from pixelhub.sdk.actions import ACTION_ID_PATTERN

log = logging.getLogger(__name__)
router = APIRouter(
    prefix="/api/apps",
    tags=["apps"],
    dependencies=[Depends(require_session), Depends(csrf_guard)],
)


def app_out(hub: Hub, app: InstalledApp) -> AppOut:
    app_id = app.manifest.id
    state = hub.display.value
    return AppOut(
        id=app_id,
        manifest=app.manifest,
        source="builtin" if app.source == BUILTIN_SOURCE else "local",
        config_schema=app.config_schema(),
        config=app.plugin.config.model_dump(mode="json"),
        enabled=hub.is_enabled(app_id),
        health=hub.engine.health(app_id),
        running=hub.engine.is_running(app_id),
        active=state.app == app_id,
        renderable=hub.can_render(app_id, state.width, state.height),
        providers=hub.app_provider_statuses(app_id),
        actions=actions_out(hub, app_id),
    )


def actions_out(hub: Hub, app_id: str) -> list[ActionOut]:
    return [
        ActionOut(id=a.id, label=a.label, icon=a.icon, input=a.input, available=available)
        for a, available in hub.engine.actions(app_id)
    ]


def _get(hub: Hub, app_id: str) -> InstalledApp:
    try:
        return hub.app(app_id)
    except UnknownAppError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("")
def list_apps(hub: HubDep) -> list[AppOut]:
    return [app_out(hub, app) for app in hub.registry.apps.values()]


@router.get("/{app_id}")
def get_app(app_id: str, hub: HubDep) -> AppOut:
    return app_out(hub, _get(hub, app_id))


@router.put("/{app_id}/config")
async def put_config(app_id: str, body: AppConfigIn, hub: HubDep) -> AppOut:
    """Validate against the app's schema, save, and apply live (422 lists field errors)."""
    _get(hub, app_id)
    return app_out(hub, await hub.set_app_config(app_id, body.config))


@router.put("/{app_id}/enabled")
async def put_enabled(app_id: str, body: AppEnabledIn, hub: HubDep) -> AppOut:
    _get(hub, app_id)
    await hub.set_app_enabled(app_id, enabled=body.enabled)
    return app_out(hub, hub.app(app_id))


ActionId = Annotated[str, Path(pattern=ACTION_ID_PATTERN, max_length=40)]


@router.post("/{app_id}/actions/{action_id}")
async def run_action(app_id: str, action_id: ActionId, hub: HubDep) -> ActionResultOut:
    """Run an app action (starting the app meanwhile if nothing shows it). ``404`` unknown
    action, ``409`` not offered now or refused by the app, ``429`` too many."""
    _get(hub, app_id)
    try:
        await hub.run_action(app_id, action_id)
    except UnknownActionError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except (ActionUnavailableError, ActionError, AppStartError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except RateLimitedError as exc:
        retry = str(max(1, round(exc.retry_after)))
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, str(exc), headers={"Retry-After": retry}
        ) from exc
    state = app_state(app_id, hub)
    return ActionResultOut(
        app=app_id,
        action=action_id,
        running=state.running,
        state=state.state,
        actions=actions_out(hub, app_id),
    )


@router.get("/{app_id}/logs")
def app_logs(app_id: str, hub: HubDep) -> list[LogLine]:
    """Recent log lines, oldest first (kept in memory only, at most 100)."""
    _get(hub, app_id)
    return hub.app_logs.lines(app_id)


@router.get("/{app_id}/state")
def app_state(app_id: str, hub: HubDep) -> AppStateOut:
    app = _get(hub, app_id)
    try:
        state = app.plugin.state()
    except Exception as exc:
        log.exception("app %s raised in state()", app_id, extra={"app_id": app_id})
        raise HTTPException(status_code=500, detail=f"state() failed: {exc!r}") from exc
    return AppStateOut(app=app_id, running=hub.engine.is_running(app_id), state=state)


@router.get("/{app_id}/sample/{profile}")
def sample(app_id: str, profile: str) -> Response:
    """A built-in display example, with simulation isolated from all installed displays."""
    png = sample_png(app_id, profile)
    if png is None:
        raise HTTPException(404, "Unknown sample app or display profile")
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=600"})
