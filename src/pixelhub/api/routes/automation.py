"""Automation (playlists, schedules, triggers, night mode, brightness) and events.

``POST /api/events`` is the generic entry for integrations and webhooks: it takes
the same event model apps emit with ``ctx.emit_event``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal
from zoneinfo import TZPATH

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from pixelhub.api.deps import HubDep, csrf_guard, require_session
from pixelhub.api.schemas import (
    AutomationOut,
    EventIn,
    EventOut,
    InterruptionOut,
    OverrideOut,
    PinOut,
    ReasonOut,
    SchedulerOut,
    SunOut,
)
from pixelhub.core.hub import Hub
from pixelhub.scheduler import AutomationSettings, Interruption, localtime
from pixelhub.scheduler.preview import Preview, preview
from pixelhub.sdk.events import priority_name
from pixelhub.settings import IDLE_APP

router = APIRouter(
    prefix="/api",
    tags=["automation"],
    dependencies=[Depends(require_session), Depends(csrf_guard)],
)


def _interruption(item: Interruption) -> InterruptionOut:
    event = item.event
    return InterruptionOut(
        source=event.source,
        kind=event.kind,
        title=event.title,
        detail=event.detail,
        priority=event.priority,
        priority_name=priority_name(event.priority),
        trigger=item.trigger,
        trigger_name=item.trigger_name,
        app=item.app,
        arrived=item.arrived,
        until=item.until,
        starts_at=item.starts_at,
    )


def scheduler_out(hub: Hub) -> SchedulerOut:
    s = hub.scheduler.status()
    reason = s.reason
    return SchedulerOut(
        active=hub.display.value.app,
        mode=s.mode,
        reason=ReasonOut(
            label=reason.label,
            until=reason.until,
            returns_to=reason.returns_to,
        ),
        since=s.since,
        next_change_at=s.next_change_at,
        next_app=s.next_app,
        override=OverrideOut(app=s.override.app, until=s.override.until, reason=s.override.reason)
        if s.override
        else None,
        interruption=_interruption(s.interruption) if s.interruption else None,
        queued=[_interruption(i) for i in s.queued],
        pending=_interruption(s.pending) if s.pending else None,
        playlist=s.playlist,
        playlist_index=s.playlist_index,
        rule=s.rule,
        pin=PinOut(app=s.pin.app, until=s.pin.until) if s.pin else None,
        night=s.night,
        brightness=s.brightness,
    )


def _planner_zone(hub: Hub) -> str:
    """Intl.DateTimeFormat needs an IANA name or offset, not an OS display name."""
    zone = hub.timezone()
    name = getattr(zone, "key", None)
    if isinstance(name, str) and name != "localtime":
        return name
    if name == "localtime":
        try:
            resolved = localtime.HOST_ZONE_FILE.resolve()
            for root in TZPATH:
                tree = Path(root).resolve()
                if resolved.is_relative_to(tree):
                    key = resolved.relative_to(tree).as_posix()
                    if key != "localtime" and not key.startswith(("posix/", "right/")):
                        return key
        except OSError:
            pass
    # Polling refreshes this numeric offset when the host enters or leaves DST.
    offset = hub.clock.now().astimezone(zone).strftime("%z")
    return f"{offset[:3]}:{offset[3:5]}"


def automation_out(hub: Hub) -> AutomationOut:
    today = hub.sun_today()
    sun = None
    if today is not None:
        day, times = today
        sun = SunOut(
            date=day.isoformat(), sunrise=times.sunrise, sunset=times.sunset, polar=times.polar
        )
    return AutomationOut(
        settings=hub.automation,
        status=scheduler_out(hub),
        timezone=_planner_zone(hub),
        sun=sun,
    )


@router.get("/automation")
def automation(hub: HubDep) -> AutomationOut:
    return automation_out(hub)


class PreviewRequest(BaseModel):
    settings: AutomationSettings
    screen: str = "main"
    week: int = Field(default=0, ge=-52, le=52)


@router.post("/automation/preview")
def preview_automation(body: PreviewRequest, hub: HubDep) -> Preview:
    """Preview a draft without affecting saved settings or advancing playlist playback."""
    plan = hub.scheduler.plan
    settings = body.settings
    available = plan.available
    if body.screen != "main":
        playable = hub.targets.available(hub.devices.runtime(body.screen))
        available = tuple(app for app in hub.registry.apps if app in playable)
        settings = AutomationSettings(
            default=settings.default, rules=settings.rules, playlists=hub.automation.playlists
        )
    return preview(
        settings,
        hub.clock.now(),
        plan.timezone or hub.timezone(),
        plan.location,
        available,
        idle_app=IDLE_APP,
        week=body.week,
    )


@router.put("/automation")
async def put_automation(body: AutomationSettings, hub: HubDep) -> AutomationOut:
    """Replace the automation settings; validated (ids must point somewhere) and applied live."""
    # Clients predating presets may submit a full document without the library.
    if "presets" not in body.model_fields_set:
        body = body.model_copy(update={"presets": hub.automation.presets})
    await hub.set_automation(body)
    return automation_out(hub)


@router.post("/events", tags=["events"])
def post_event(body: EventIn, hub: HubDep) -> EventOut:
    """Raise an event as an app would; the triggers decide what happens (see ``outcome``)."""
    result = hub.app_event(body)
    return EventOut(outcome=result.outcome, trigger=result.trigger, status=scheduler_out(hub))


@router.delete("/events/active", tags=["events"], status_code=status.HTTP_204_NO_CONTENT)
def dismiss_event(hub: HubDep) -> None:
    """End the current interruption now (a queued one may follow)."""
    if not hub.dismiss_event():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no interruption is showing")


@router.post("/events/pending/{choice}", tags=["events"])
def pending_event(choice: Literal["stay", "go"], hub: HubDep) -> SchedulerOut:
    """The takeover being announced: ``stay`` cancels it, ``go`` shows it now."""
    if not hub.pending_choice(choice, "api"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no takeover is being announced")
    return scheduler_out(hub)
