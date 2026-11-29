"""The LED panel (HUB75) driver settings and status, and restarting the service."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel

from pixelhub.api.deps import HubDep, csrf_guard, require_session
from pixelhub.core.panel import PanelStatus
from pixelhub.settings import PanelSettings

router = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_session), Depends(csrf_guard)],
)


class RestartOut(BaseModel):
    restarting: Literal[True] = True


@router.get("/display/panel", tags=["display"])
def get_panel(hub: HubDep) -> PanelSettings:
    return hub.panel.settings


@router.put("/display/panel", tags=["display"])
async def put_panel(body: PanelSettings, hub: HubDep) -> PanelSettings:
    """Brightness, rotation, colour and on/off apply live; other driver options need a restart.

    While the output is on, the display's width and height are set from the panel layout.
    """
    await hub.set_panel(body)
    return hub.panel.settings


@router.get("/display/panel/status", tags=["display"])
def panel_status(hub: HubDep) -> PanelStatus:
    return hub.panel.status()


@router.post("/system/restart", tags=["system"], status_code=status.HTTP_202_ACCEPTED)
def restart(request: Request, tasks: BackgroundTasks) -> RestartOut:
    """Exit so the service manager starts PixelHub again: under systemd, or as a
    container's main process (its restart policy brings it back)."""
    handler = getattr(request.app.state, "restart", None)
    if handler is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "PixelHub is not running under systemd or as a container's main process; "
            "restart it yourself",
        )
    tasks.add_task(handler)
    return RestartOut()
