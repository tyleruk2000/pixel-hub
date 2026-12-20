"""Display targets and device pairing (management; session required). docs/api.md#displays."""

from __future__ import annotations

import io
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field

from pixelhub.api.deps import HubDep, csrf_guard, require_session
from pixelhub.api.routes.apps import ActionId
from pixelhub.api.schemas import ActionOut, AppConfigIn
from pixelhub.apps.living_city import CityScene
from pixelhub.apps.living_city.art import Scene
from pixelhub.apps.living_city.render import animate
from pixelhub.core.devices import AssignmentConflictError, DeviceNotFoundError, PairingCodeError
from pixelhub.core.errors import RateLimitedError, SettingsError
from pixelhub.core.hub import TEST_PATTERN_APP, Hub
from pixelhub.devices.capabilities import Button, DisplayCapabilities, Technology
from pixelhub.devices.discovery import DiscoverySettings, DiscoveryStatus
from pixelhub.devices.encode import quantise
from pixelhub.devices.profiles import (
    BUILTIN_PROFILES,
    browser_matrix,
    local_panel,
    render_profile_for,
)
from pixelhub.devices.protocol import Command
from pixelhub.devices.targets import (
    MAIN_TARGET,
    SWIPES,
    Assignment,
    TargetId,
    TargetSettings,
)
from pixelhub.engine import ActionUnavailableError, AppStartError, UnknownActionError
from pixelhub.sdk import ActionError, InputAction, RenderProfile

router = APIRouter(
    prefix="/api",
    tags=["displays"],
    dependencies=[Depends(require_session), Depends(csrf_guard)],
)

TargetStatus = Literal["online", "sleeping", "offline", "pending", "revoked"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ScheduleAssignment(BaseModel):
    kind: Literal["schedule"] = "schedule"
    """The main display: the scheduler decides (docs/automation.md)."""


class Effective(BaseModel):
    """What the server actually uses for the display now."""

    pixel_format: str
    compression: str
    mode: Literal["pull", "push", "stream"]
    brightness: int | None
    max_frame_rate: float
    render_profile: RenderProfile
    logical_width: int
    logical_height: int


class Telemetry(BaseModel):
    last_seen: datetime | None = None
    address: str | None = None
    rssi_dbm: int | None = None
    battery_pct: int | None = None
    battery_mv: int | None = None
    charging: bool | None = None
    firmware_version: str | None = None
    uptime_s: int | None = None
    free_heap_bytes: int | None = None
    last_frame_at: datetime | None = None
    frame_id: int | None = None
    frames_sent: int = 0
    next_check_in: datetime | None = None
    paired_at: datetime | None = None
    collected_from: str | None = None


class TargetOut(BaseModel):
    id: str
    name: str
    group: str
    kind: Literal["main", "device", "virtual"]
    profile: str | None
    model: str
    technology: Technology
    status: TargetStatus
    app: str | None
    next_switch: datetime | None = None
    next_app: str | None = None
    schedule_rule: str | None = None
    available_apps: list[str] | None = None
    assignment: Assignment | ScheduleAssignment
    settings: TargetSettings
    effective: Effective
    telemetry: Telemetry
    capabilities: DisplayCapabilities
    configured_apps: list[str] = Field(default_factory=list)
    recommended: list[str]
    """Apps recommended for this display's technology (a hint, never a restriction)."""


class TargetAppConfig(BaseModel):
    config: dict[str, Any]
    inherited: bool


class ActionScope(_In):
    inherited: bool = Field(strict=True)
    revision: str = Field(min_length=1, max_length=64)


class TargetActions(ActionScope):
    actions: list[ActionOut]


class TargetIn(_In):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    group: str | None = Field(default=None, max_length=40)
    settings: TargetSettings | None = None
    """Ignored for the main display (its size, rotation and brightness are Display settings)."""
    assignment: Assignment | None = None
    expected_assignment: Assignment | None = None


class PanoramaPanel(_In):
    id: TargetId
    expected_assignment: Assignment


class PanoramaIn(_In):
    panels: list[PanoramaPanel] = Field(min_length=2, max_length=4)
    scene: CityScene = "skyline"
    clock: bool = True
    weather: bool = True
    aircraft: bool = False


class VirtualIn(_In):
    profile: str = Field(min_length=3, max_length=40)
    name: str | None = Field(default=None, min_length=1, max_length=64)


class ApproveIn(_In):
    code: str = Field(min_length=6, max_length=12)
    name: str = Field(min_length=1, max_length=64)
    group: str = Field(default="", max_length=40)
    replace: str | None = Field(
        default=None, max_length=40, description="A target whose settings and assignment move over"
    )


class CommandIn(_In):
    command: Literal["set_brightness", "restart", "identify", "refetch_config"]
    value: int | None = Field(default=None, ge=0, le=100)
    duration_s: int | None = Field(default=None, ge=1, le=600)
    pattern: Literal["flash", "test_pattern"] | None = None


class TestPatternIn(_In):
    duration_s: int = Field(default=30, ge=5, le=600)


class OperatorEvent(_In):
    """Input from the emulator, in upright coordinates of the display's logical canvas."""

    kind: Literal["tap", "long_press", "swipe", "action", "button"]
    button: Button | None = None
    x: int | None = Field(default=None, ge=0, le=4095)
    y: int | None = Field(default=None, ge=0, le=4095)
    direction: Literal["left", "right", "up", "down"] | None = None
    name: InputAction | None = None


class OperatorInput(_In):
    events: list[OperatorEvent] = Field(min_length=1, max_length=32)


class ProfileOut(BaseModel):
    id: str
    label: str
    description: str
    technology: Technology
    native_width: int
    native_height: int
    orientation: int
    colour: str
    render_profile: RenderProfile


class PendingOut(BaseModel):
    pairing_id: str
    model: str
    """As reported by the device: not verified."""
    reported_id: str
    technology: Technology
    native_width: int
    native_height: int
    firmware_version: str
    address: str
    created_at: datetime
    expires_at: datetime


class StatusEntryOut(BaseModel):
    at: datetime
    report: dict[str, Any]


class DiagnosticsOut(BaseModel):
    statuses: list[StatusEntryOut]
    log: list[str]
    pending_commands: list[dict[str, Any]]


def _recommended(hub: Hub, technology: Technology, profile: RenderProfile) -> list[str]:
    apps = []
    for app_id, app in hub.registry.apps.items():
        manifest = app.manifest
        fits = technology in manifest.suits if manifest.suits else profile in manifest.profiles
        if fits and hub.is_enabled(app_id):
            apps.append(app_id)
    return apps


def _main_out(hub: Hub) -> TargetOut:
    d = hub.display_settings
    panel = hub.panel.settings
    caps = local_panel(d.width, d.height) if panel.enabled else browser_matrix(d.width, d.height)
    state = hub.display.value
    return TargetOut(
        id=MAIN_TARGET,
        name=hub.main_target.name,
        group=hub.main_target.group,
        kind="main",
        profile=None,
        model=caps.model,
        technology=caps.technology,
        status="online",
        app=state.app,
        assignment=ScheduleAssignment(),
        settings=TargetSettings(orientation=d.rotation, brightness=d.brightness, theme=d.theme),
        effective=Effective(
            pixel_format="RGB888",
            compression="none",
            mode="stream",
            brightness=state.brightness,
            max_frame_rate=50,
            render_profile=RenderProfile.MATRIX,
            logical_width=state.width,
            logical_height=state.height,
        ),
        telemetry=Telemetry(),
        capabilities=caps,
        recommended=_recommended(hub, caps.technology, RenderProfile.MATRIX),
    )


def target_out(hub: Hub, target_id: str) -> TargetOut:
    if target_id == MAIN_TARGET:
        return _main_out(hub)
    devices = hub.devices
    try:
        runtime = devices.runtime(target_id)
    except DeviceNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no display {target_id!r}") from exc
    target, caps = runtime.target, runtime.capabilities
    now = hub.clock.now()
    link = runtime.link
    telemetry = Telemetry()
    state: TargetStatus = "online"
    if target.kind == "device":
        token = devices.token_info(target.id)
        if link is None or token is None:
            state = "revoked"
        elif devices.awaiting_collection(target.id):
            state = "pending"
        else:
            state = link.status(now)
        if link is not None:
            report = link.latest_status
            telemetry = Telemetry(
                last_seen=link.last_contact,
                address=link.address,
                rssi_dbm=report.rssi_dbm if report else None,
                battery_pct=report.battery_pct if report else None,
                battery_mv=report.battery_mv if report else None,
                charging=report.charging if report else None,
                firmware_version=report.firmware_version if report else caps.firmware_version,
                uptime_s=report.uptime_s if report else None,
                free_heap_bytes=report.free_heap_bytes if report else None,
                last_frame_at=link.last_frame_at,
                frame_id=link.frame_id or None,
                frames_sent=link.frames_sent,
                next_check_in=link.expected_next,
                paired_at=token.paired_at if token else None,
                collected_from=(token.collected_from or None) if token else None,
            )
    choice = devices.choice(runtime)
    view = runtime.view
    profile = render_profile_for(caps)
    return TargetOut(
        configured_apps=sorted(runtime.instances),
        id=target.id,
        name=target.name,
        group=target.group,
        kind=target.kind,
        profile=target.profile,
        model=caps.model,
        technology=caps.technology,
        status=state,
        app=runtime.app,
        next_switch=hub.targets.next_switch(runtime),
        next_app=runtime.next_app,
        schedule_rule=runtime.schedule_rule,
        available_apps=sorted(hub.targets.available(runtime)),
        assignment=target.assignment,
        settings=target.settings,
        effective=Effective(
            pixel_format=choice.format,
            compression=choice.compression,
            mode=choice.mode,
            brightness=devices.brightness(runtime),
            max_frame_rate=choice.max_frame_rate,
            render_profile=profile,
            logical_width=view.width,
            logical_height=view.height,
        ),
        telemetry=telemetry,
        capabilities=caps,
        recommended=_recommended(hub, caps.technology, profile),
    )


def _runtime_or_404(hub: Hub, target_id: str) -> None:
    if target_id != MAIN_TARGET and hub.targets.get(target_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no display {target_id!r}")


@router.get("/targets")
def list_targets(hub: HubDep) -> list[TargetOut]:
    """The main display first, then every other display in the order they were added."""
    return [_main_out(hub), *(target_out(hub, r.id) for r in hub.targets.all())]


@router.get("/targets/profiles")
def profiles() -> list[ProfileOut]:
    """Built-in capability profiles for virtual displays and the emulator."""
    return [
        ProfileOut(
            id=p.id,
            label=p.label,
            description=p.description,
            technology=p.capabilities.technology,
            native_width=p.capabilities.native_width,
            native_height=p.capabilities.native_height,
            orientation=p.orientation,
            colour=p.capabilities.colour,
            render_profile=render_profile_for(p.capabilities),
        )
        for p in BUILTIN_PROFILES
    ]


@router.post("/targets/virtual", status_code=status.HTTP_201_CREATED)
async def add_virtual(body: VirtualIn, hub: HubDep) -> TargetOut:
    runtime = await hub.devices.create_virtual(body.profile, body.name)
    return target_out(hub, runtime.id)


@router.get("/targets/panorama/preview/{scene}", response_class=Response)
def scene_preview(scene: CityScene, panels: Annotated[int, Query(ge=1, le=4)] = 1) -> Response:
    """A small sample of the artwork. No settings, running sessions or provider requests."""
    phase = (
        "night"
        if scene
        in {
            "alley",
            "highway",
            "aurora",
            "observatory",
            "tokyo",
            "skyline",
            "orbital",
            "market",
            "forest",
            "alien",
            "circuit",
        }
        else "day"
        if scene in {"falls", "summit", "ocean", "island", "arctic", "countryside"}
        else "twilight"
    )
    sample = Scene(
        160 * panels,
        90,
        phase,
        125,
        scene,
        paper=False,
        overcast=False,
        seed=100,
        clock_minutes=570,
    )
    buf = io.BytesIO()
    animate(sample, 256, "", flight=False).save(buf, format="PNG")
    return Response(buf.getvalue(), media_type="image/png")


@router.post("/targets/panorama")
async def panorama(body: PanoramaIn, hub: HubDep) -> list[TargetOut]:
    try:
        await hub.devices.set_panorama(
            [(panel.id, panel.expected_assignment) for panel in body.panels],
            body.model_dump(exclude={"panels"}),
        )
    except AssignmentConflictError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "An assignment changed. Reload to review your displays."
        ) from exc
    return [target_out(hub, panel.id) for panel in body.panels]


@router.get("/targets/{target_id}")
def get_target(target_id: str, hub: HubDep) -> TargetOut:
    return target_out(hub, target_id)


@router.get("/targets/{target_id}/apps/{app_id}/config")
async def target_app_config(target_id: str, app_id: str, hub: HubDep) -> TargetAppConfig:
    instance, inherited = hub.target_app_runtime(target_id, app_id)
    return TargetAppConfig(
        config=instance.app.plugin.config.model_dump(mode="json"), inherited=inherited
    )


@router.put("/targets/{target_id}/apps/{app_id}/config")
async def put_target_app_config(
    target_id: str, app_id: str, body: AppConfigIn, hub: HubDep
) -> TargetAppConfig:
    if target_id == MAIN_TARGET:
        raise HTTPException(status.HTTP_409_CONFLICT, "the main display uses shared app settings")
    await hub.devices.set_app_config(target_id, app_id, body.config)
    return await target_app_config(target_id, app_id, hub)


@router.delete("/targets/{target_id}/apps/{app_id}/config")
async def reset_target_app_config(target_id: str, app_id: str, hub: HubDep) -> TargetAppConfig:
    if target_id == MAIN_TARGET:
        raise HTTPException(status.HTTP_409_CONFLICT, "the main display uses shared app settings")
    await hub.devices.set_app_config(target_id, app_id, None)
    return await target_app_config(target_id, app_id, hub)


@router.get("/targets/{target_id}/apps/{app_id}/actions")
async def target_actions(target_id: str, app_id: str, hub: HubDep) -> TargetActions:
    """Read action availability for this display. Never invoke actions on read."""
    runtime, inherited = hub.target_app_runtime(target_id, app_id)
    enabled = hub.is_enabled(app_id)
    return TargetActions(
        inherited=inherited,
        revision=runtime.revision,
        actions=[
            ActionOut(
                id=a.id, label=a.label, icon=a.icon, input=a.input, available=enabled and available
            )
            for a, available in hub.engine.actions(app_id, instance=runtime)
        ],
    )


@router.post("/targets/{target_id}/apps/{app_id}/actions/{action_id}")
async def run_target_action(
    target_id: str, app_id: str, action_id: ActionId, body: ActionScope, hub: HubDep
) -> TargetActions:
    """Run only against the exact saved instance and scope the operator reviewed."""
    try:
        await hub.run_action(
            app_id,
            action_id,
            target_id=target_id,
            inherited=body.inherited,
            revision=body.revision,
        )
    except UnknownActionError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except (ActionUnavailableError, ActionError, AppStartError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except RateLimitedError as exc:
        retry = str(max(1, round(exc.retry_after)))
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, str(exc), headers={"Retry-After": retry}
        ) from exc
    return await target_actions(target_id, app_id, hub)


@router.put("/targets/{target_id}")
async def put_target(target_id: str, body: TargetIn, hub: HubDep) -> TargetOut:
    if target_id == MAIN_TARGET:
        if body.name is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "a name is required")
        group = hub.main_target.group if body.group is None else body.group
        await hub.set_main_target(body.name, group)
        return _main_out(hub)
    try:
        await hub.devices.update(
            target_id,
            name=body.name,
            group=body.group,
            settings=body.settings,
            assignment=body.assignment,
            expected_assignment=body.expected_assignment,
        )
    except AssignmentConflictError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The assignment changed on another screen. Reload to review it.",
        ) from exc
    return target_out(hub, target_id)


@router.delete("/targets/{target_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_target(target_id: str, hub: HubDep) -> Response:
    if target_id == MAIN_TARGET:
        raise HTTPException(status.HTTP_409_CONFLICT, "the main display cannot be removed")
    if not await hub.devices.delete(target_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no display {target_id!r}")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/targets/{target_id}/revoke")
async def revoke(target_id: str, hub: HubDep) -> TargetOut:
    """Delete the device's token (it must pair again) and close its connection."""
    _runtime_or_404(hub, target_id)
    if not await hub.devices.revoke(target_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "this display has no token to revoke")
    return target_out(hub, target_id)


@router.post("/targets/{target_id}/commands")
async def command(target_id: str, body: CommandIn, hub: HubDep) -> Command:
    _runtime_or_404(hub, target_id)
    runtime = hub.devices.runtime(target_id)
    if runtime.link is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "only paired devices take commands")
    params = body.model_dump(exclude_none=True, exclude={"command"})
    return await hub.devices.command(runtime, body.command, **params)


@router.post("/targets/{target_id}/test-pattern")
def test_pattern(target_id: str, body: TestPatternIn, hub: HubDep) -> TargetOut:
    """Show the test pattern on this display only, then its assignment again."""
    if target_id == MAIN_TARGET:
        hub.start_test_pattern(body.duration_s)
        return _main_out(hub)
    _runtime_or_404(hub, target_id)
    if TEST_PATTERN_APP not in hub.registry.apps:
        raise SettingsError("the test pattern app is not available")
    hub.devices.show_test_pattern(target_id, body.duration_s, TEST_PATTERN_APP)
    return target_out(hub, target_id)


@router.post("/targets/{target_id}/input")
async def operator_input(target_id: str, body: OperatorInput, hub: HubDep) -> dict[str, list[str]]:
    """Touch and actions from the emulator (upright coordinates), as a device would send."""
    _runtime_or_404(hub, target_id)
    if target_id == MAIN_TARGET:
        raise HTTPException(status.HTTP_409_CONFLICT, "the main display takes no input")
    runtime = hub.devices.runtime(target_id)
    settings = runtime.target.settings
    if not settings.accept_input:
        return {"results": []}
    results = []
    for event in body.events:
        if event.kind == "action":
            action = event.name
        elif event.kind == "swipe":
            action = settings.input_action(SWIPES.get(event.direction or ""))
        elif event.kind == "button":
            action = settings.input_action(event.button)
        else:
            action = settings.input_action(event.kind)
        if action is not None:
            results.append(hub.targets.act(runtime, action, event.x, event.y).text)
    return {"results": results}


@router.get(
    "/targets/{target_id}/frame.png",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}},
)
def frame_png(target_id: str, hub: HubDep) -> Response:
    """The display's current frame upright, exactly as its pixel format shows it."""
    if target_id == MAIN_TARGET:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "use /api/display/frame.png")
    _runtime_or_404(hub, target_id)
    runtime = hub.devices.runtime(target_id)
    if runtime.latest is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "no frame yet")
    image = quantise(runtime.latest.to_image(), hub.devices.choice(runtime).format)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return Response(
        buffer.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"}
    )


@router.get("/targets/{target_id}/diagnostics")
def diagnostics(target_id: str, hub: HubDep) -> DiagnosticsOut:
    _runtime_or_404(hub, target_id)
    runtime = hub.devices.runtime(target_id) if target_id != MAIN_TARGET else None
    link = runtime.link if runtime is not None else None
    if link is None:
        return DiagnosticsOut(statuses=[], log=[], pending_commands=[])
    now = hub.clock.now()
    return DiagnosticsOut(
        statuses=[
            StatusEntryOut(at=s.at, report=s.report.model_dump(mode="json"))
            for s in reversed(link.statuses)
        ],
        log=list(reversed(link.log)),
        pending_commands=[c.document() for c in link.pending_commands(now)],
    )


class DiscoveryOut(BaseModel):
    mdns: bool
    status: DiscoveryStatus


@router.get("/settings/discovery", tags=["settings"])
def get_discovery(hub: HubDep) -> DiscoveryOut:
    return DiscoveryOut(mdns=hub.discovery_settings.mdns, status=hub.discovery.status)


@router.put("/settings/discovery", tags=["settings"])
async def put_discovery(body: DiscoverySettings, hub: HubDep) -> DiscoveryOut:
    """Advertise ``_pixelhub._tcp`` by mDNS (needs the optional ``mdns`` extra)."""
    status = await hub.set_discovery(body)
    return DiscoveryOut(mdns=body.mdns, status=status)


# -- pairing -----------------------------------------------------------------------------


@router.get("/devices/pending")
def pending(hub: HubDep) -> list[PendingOut]:
    """Devices waiting to pair. Their codes are not listed: type the one on the device."""
    return [
        PendingOut(
            pairing_id=e.pairing_id,
            model=e.capabilities.model,
            reported_id=e.capabilities.id,
            technology=e.capabilities.technology,
            native_width=e.capabilities.native_width,
            native_height=e.capabilities.native_height,
            firmware_version=e.capabilities.firmware_version,
            address=e.address,
            created_at=e.created_at,
            expires_at=e.expires_at,
        )
        for e in hub.devices.pending()
    ]


@router.post("/devices/approve")
async def approve(body: ApproveIn, hub: HubDep) -> TargetOut:
    """Pair the device that shows ``code`` on its screen."""
    try:
        runtime = await hub.devices.approve(body.code, body.name, body.group, body.replace)
    except PairingCodeError as exc:
        raise SettingsError(str(exc)) from exc
    except DeviceNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no display {body.replace!r}") from exc
    return target_out(hub, runtime.id)


@router.delete("/devices/pending/{pairing_id}", status_code=status.HTTP_204_NO_CONTENT)
def reject(pairing_id: Annotated[str, Field(max_length=64)], hub: HubDep) -> Response:
    if not hub.devices.reject(pairing_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such pending device")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
