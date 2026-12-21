"""Display, diagnostics and system endpoints (all require a session)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status

from pixelhub.api.deps import HubDep, csrf_guard, require_session
from pixelhub.api.routes.automation import scheduler_out
from pixelhub.api.schemas import SchedulerOut, SelectIn, TestPatternIn
from pixelhub.core.clients import DisplayClient
from pixelhub.core.events import Event
from pixelhub.core.system import SystemInfo
from pixelhub.settings import DisplaySettings

router = APIRouter(
    prefix="/api",
    tags=["management"],
    dependencies=[Depends(require_session), Depends(csrf_guard)],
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
    """Show an app now and keep it until the next schedule boundary ("pin"). Ends
    diagnostics and non-critical interruptions; later events still interrupt."""
    await hub.select_app(body.app)
    return scheduler_out(hub)


@router.delete("/display/active", tags=["display"])
async def resume_schedule(hub: HubDep) -> SchedulerOut:
    """End a pin: the schedule decides what to show again."""
    await hub.resume_schedule()
    return scheduler_out(hub)


@router.get("/display/clients", tags=["display"])
def display_clients(hub: HubDep) -> list[DisplayClient]:
    return hub.clients.all()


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
