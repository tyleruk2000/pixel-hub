"""Display, automation, diagnostics and system endpoints (all require a session)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status

from pixelhub.api.deps import HubDep, csrf_guard, require_session
from pixelhub.api.schemas import (
    AutomationOut,
    OverrideOut,
    SchedulerOut,
    SelectIn,
    TestPatternIn,
)
from pixelhub.core.clients import DisplayClient
from pixelhub.core.events import Event
from pixelhub.core.hub import SETUP_APP, Hub
from pixelhub.core.system import SystemInfo
from pixelhub.settings import DisplaySettings, RotationSettings

router = APIRouter(
    prefix="/api",
    tags=["management"],
    dependencies=[Depends(require_session), Depends(csrf_guard)],
)


def scheduler_out(hub: Hub) -> SchedulerOut:
    status_ = hub.scheduler.status()
    override = status_.override
    return SchedulerOut(
        active=hub.display.value.app,
        mode="setup" if hub.display.value.app == SETUP_APP else status_.mode,
        since=status_.since,
        next_change_at=status_.next_change_at,
        override=OverrideOut(app=override.app, until=override.until, reason=override.reason)
        if override
        else None,
        playlist_index=status_.playlist_index,
    )


# -- display -----------------------------------------------------------------------------


@router.get("/display/settings", tags=["display"])
def get_display_settings(hub: HubDep) -> DisplaySettings:
    return hub.display_settings


@router.put("/display/settings", tags=["display"])
async def put_display_settings(body: DisplaySettings, hub: HubDep) -> DisplaySettings:
    """Applied live: connected display clients get a new hello with the new geometry."""
    await hub.set_display(body)
    return hub.display_settings


@router.post("/display/active", tags=["display"])
async def select_active(body: SelectIn, hub: HubDep) -> SchedulerOut:
    """Show an app now and keep showing it: turns rotation off and ends any override."""
    await hub.select_app(body.app)
    return scheduler_out(hub)


@router.get("/display/clients", tags=["display"])
def display_clients(hub: HubDep) -> list[DisplayClient]:
    return hub.clients.all()


# -- automation --------------------------------------------------------------------------


@router.get("/automation", tags=["automation"])
def automation(hub: HubDep) -> AutomationOut:
    return AutomationOut(rotation=hub.rotation, status=scheduler_out(hub))


@router.put("/automation/rotation", tags=["automation"])
async def put_rotation(body: RotationSettings, hub: HubDep) -> AutomationOut:
    await hub.set_rotation(body)
    return AutomationOut(rotation=hub.rotation, status=scheduler_out(hub))


# -- diagnostics -------------------------------------------------------------------------


@router.post("/diagnostics/test-pattern", tags=["diagnostics"])
def start_test_pattern(body: TestPatternIn, hub: HubDep) -> SchedulerOut:
    """Show the test pattern app for ``duration_s``, then return to the previous app."""
    hub.start_test_pattern(body.duration_s)
    return scheduler_out(hub)


@router.delete(
    "/diagnostics/test-pattern", tags=["diagnostics"], status_code=status.HTTP_204_NO_CONTENT
)
def stop_test_pattern(hub: HubDep) -> None:
    hub.stop_test_pattern()


# -- system and events -------------------------------------------------------------------


@router.get("/system", tags=["system"])
def system(hub: HubDep) -> SystemInfo:
    return hub.system.snapshot()


@router.get("/events", tags=["system"])
def events(hub: HubDep) -> list[Event]:
    """Recent events, newest first (in memory only). Live updates: ``/ws/events``."""
    return hub.events.recent()
