"""Browser dashboards: management (session), display actions (session or display link),
fonts, and the ``/ws/dashboard`` state stream. See docs/dashboards.md."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from importlib import resources
from typing import TYPE_CHECKING, Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Request, WebSocket, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from starlette.websockets import WebSocketDisconnect

from pixelhub.api.deps import HubDep, csrf_guard, is_authenticated, require_session, same_origin
from pixelhub.core.errors import RateLimitedError
from pixelhub.dashboards import catalogue
from pixelhub.dashboards.basemap import basemap_representation, choose_encoding, matches_etag
from pixelhub.dashboards.feeds import Subscriber
from pixelhub.dashboards.marketplace import GALLERY, GalleryEntry, LayoutPreset, export_preset
from pixelhub.dashboards.model import (
    MAX_DASHBOARDS,
    MAX_PAGES,
    MAX_SOURCE_ID_LENGTH,
    MAX_STACK_CHILDREN,
    MAX_WIDGETS,
    BrowserAssignment,
    BrowserId,
    BrowserScreen,
    Dashboard,
    DashboardBody,
    DashboardId,
)
from pixelhub.dashboards.service import DashboardNotFoundError, Grant, ScreenConflictError
from pixelhub.dashboards.templates import TEMPLATES
from pixelhub.engine import ActionUnavailableError, AppStartError, UnknownActionError
from pixelhub.engine.tasks import cancel_and_wait
from pixelhub.sdk import ActionError
from pixelhub.sdk.actions import ACTION_ID_PATTERN
from pixelhub.sdk.basemap import Scale

if TYPE_CHECKING:
    from pixelhub.core.hub import Hub
    from pixelhub.dashboards.store import DashboardToken

log = logging.getLogger(__name__)

STREAM_PROTOCOL = 1
HEARTBEAT_S = 15.0
MAX_PREVIEW_SOURCES = MAX_PAGES * MAX_WIDGETS * MAX_STACK_CHILDREN

manage = APIRouter(
    prefix="/api/dashboards",
    tags=["dashboards"],
    dependencies=[Depends(require_session), Depends(csrf_guard)],
)
display = APIRouter(prefix="/api/dashboards", tags=["dashboards (display)"])
stream = APIRouter()


# -- schemas ---------------------------------------------------------------------------


class LinkOut(BaseModel):
    control: bool
    created_at: datetime


class SummaryOut(BaseModel):
    id: str
    name: str
    theme: str
    access: str
    pages: int
    widgets: int
    updated_at: datetime
    has_draft: bool
    link: LinkOut | None


class DetailOut(BaseModel):
    dashboard: Dashboard
    draft: DashboardBody | None
    draft_saved_at: datetime | None
    link: LinkOut | None
    default: bool


class TemplateOut(BaseModel):
    id: str
    name: str
    description: str
    apps: list[str]
    dashboard: DashboardBody


class CreateIn(BaseModel):
    template: str | None = Field(default=None, max_length=40)
    name: str | None = Field(default=None, max_length=60)
    dashboard: DashboardBody | None = Field(default=None, description="Import: a whole body")


class OrderIn(BaseModel):
    ids: list[DashboardId] = Field(max_length=MAX_DASHBOARDS)


class LinkIn(BaseModel):
    control: bool = False


class LinkCreatedOut(BaseModel):
    token: str
    """Shown once; the server keeps only its hash."""
    path: str
    link: LinkOut


class DisplayActionOut(BaseModel):
    app: str
    action: str
    state: dict[str, Any]


# -- helpers ---------------------------------------------------------------------------


def _link(token: DashboardToken | None) -> LinkOut | None:
    return None if token is None else LinkOut(control=token.control, created_at=token.created_at)


def _detail(hub: Hub, dashboard_id: str) -> DetailOut:
    stored = _stored(hub, dashboard_id)
    return DetailOut(
        dashboard=stored.dashboard,
        draft=stored.draft,
        draft_saved_at=stored.draft_saved_at,
        link=_link(hub.dashboards.token_info(dashboard_id)),
        default=hub.dashboards.default_id() == dashboard_id,
    )


def _stored(hub: Hub, dashboard_id: str) -> Any:  # noqa: ANN401 - StoredDashboard
    try:
        return hub.dashboards.get(dashboard_id)
    except DashboardNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no dashboard {dashboard_id}") from exc


# -- management ------------------------------------------------------------------------


@manage.get("")
def list_dashboards(hub: HubDep) -> list[SummaryOut]:
    return [
        SummaryOut(
            id=s.dashboard.id,
            name=s.dashboard.name,
            theme=s.dashboard.theme,
            access=s.dashboard.access,
            pages=len(s.dashboard.pages),
            widgets=sum(len(p.widgets) for p in s.dashboard.pages),
            updated_at=s.dashboard.updated_at,
            has_draft=s.draft is not None,
            link=_link(hub.dashboards.token_info(s.dashboard.id)),
        )
        for s in hub.dashboards.all()
    ]


@manage.get("/templates")
def list_templates() -> list[TemplateOut]:
    return [
        TemplateOut(
            id=t.id, name=t.name, description=t.description, apps=list(t.apps), dashboard=t.build()
        )
        for t in TEMPLATES
    ]


@manage.post("", status_code=201)
async def create_dashboard(body: CreateIn, hub: HubDep) -> DetailOut:
    """From a template (``template``), or an imported body (``dashboard``)."""
    if body.dashboard is not None:
        stored = await hub.dashboards.create(body.dashboard)
    else:
        try:
            stored = await hub.dashboards.create_from_template(body.template or "blank", body.name)
        except DashboardNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such template") from exc
    return _detail(hub, stored.dashboard.id)


@manage.put("/order")
async def put_order(body: OrderIn, hub: HubDep) -> list[SummaryOut]:
    """The first dashboard is the default (``/display/dashboard``)."""
    await hub.dashboards.reorder(body.ids)
    return list_dashboards(hub)


class ScreenOut(BrowserScreen):
    dashboard_name: str
    page_name: str


class ScreenRevision(BaseModel):
    revision: int = Field(ge=1)


class ScreenEdit(BrowserAssignment):
    revision: int = Field(ge=1)


def _screen_out(hub: Hub, screen: BrowserScreen) -> ScreenOut:
    board = hub.dashboards.get(screen.dashboard_id).dashboard
    page = next((p for p in board.pages if p.id == screen.page_id), board.pages[0])
    return ScreenOut(**screen.model_dump(), dashboard_name=board.name, page_name=page.name)


@manage.get("/screens")
async def browser_screens(hub: HubDep) -> list[ScreenOut]:
    return [_screen_out(hub, screen) for screen in hub.dashboards.screens()]


@manage.post("/screens", status_code=201)
async def add_browser_screen(body: BrowserAssignment, hub: HubDep) -> ScreenOut:
    return _screen_out(hub, await hub.dashboards.save_screen(body))


@manage.put("/screens/{screen_id}")
async def edit_browser_screen(screen_id: BrowserId, body: ScreenEdit, hub: HubDep) -> ScreenOut:
    assignment = BrowserAssignment.model_validate(body.model_dump(exclude={"revision"}))
    try:
        screen = await hub.dashboards.save_screen(
            assignment, screen_id=screen_id, revision=body.revision
        )
    except ScreenConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return _screen_out(hub, screen)


@manage.delete("/screens/{screen_id}", status_code=204)
async def remove_browser_screen(screen_id: BrowserId, body: ScreenRevision, hub: HubDep) -> None:
    try:
        await hub.dashboards.remove_screen(screen_id, body.revision)
    except ScreenConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@manage.get("/marketplace")
def marketplace() -> tuple[GalleryEntry, ...]:
    return GALLERY


@manage.get("/marketplace/catalogue")
def saved_catalogue(hub: HubDep) -> catalogue.Address:
    return catalogue.Address.model_validate(hub.store.settings().get(catalogue.SETTING, {}))


@manage.post("/marketplace/catalogue")
async def browse_catalogue(body: catalogue.Browse, hub: HubDep) -> tuple[GalleryEntry, ...]:
    try:
        entries = await catalogue.browse(body)
    except catalogue.CatalogueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if body.remember and body.url:
        await asyncio.to_thread(hub.store.put_setting, catalogue.SETTING, {"url": body.url})
    return entries


@manage.delete("/marketplace/catalogue", status_code=204)
async def forget_catalogue(hub: HubDep) -> None:
    await asyncio.to_thread(hub.store.put_setting, catalogue.SETTING, {})


@manage.post("/marketplace/review")
def review_layout(preset: LayoutPreset) -> DashboardBody:
    """Preview only. Creation is an explicit, separate POST to /api/dashboards."""
    return preset.preview()


@manage.get("/{dashboard_id}/preset")
def shared_layout(dashboard_id: DashboardId, hub: HubDep) -> LayoutPreset:
    return export_preset(_stored(hub, dashboard_id).dashboard)


@manage.get("/{dashboard_id}")
def get_dashboard(dashboard_id: str, hub: HubDep) -> DetailOut:
    return _detail(hub, dashboard_id)


@manage.put("/{dashboard_id}")
async def publish(dashboard_id: str, body: DashboardBody, hub: HubDep) -> DetailOut:
    """Publish: displays showing it update at once; the draft is dropped."""
    _stored(hub, dashboard_id)
    await hub.dashboards.publish(dashboard_id, body)
    return _detail(hub, dashboard_id)


@manage.put("/{dashboard_id}/draft")
async def save_draft(dashboard_id: str, body: DashboardBody, hub: HubDep) -> DetailOut:
    _stored(hub, dashboard_id)
    await hub.dashboards.save_draft(dashboard_id, body)
    return _detail(hub, dashboard_id)


@manage.delete("/{dashboard_id}/draft")
async def discard_draft(dashboard_id: str, hub: HubDep) -> DetailOut:
    _stored(hub, dashboard_id)
    await hub.dashboards.discard_draft(dashboard_id)
    return _detail(hub, dashboard_id)


@manage.post("/{dashboard_id}/duplicate", status_code=201)
async def duplicate(dashboard_id: str, hub: HubDep) -> DetailOut:
    _stored(hub, dashboard_id)
    stored = await hub.dashboards.duplicate(dashboard_id)
    return _detail(hub, stored.dashboard.id)


@manage.delete("/{dashboard_id}", status_code=204)
async def delete_dashboard(dashboard_id: str, hub: HubDep) -> None:
    _stored(hub, dashboard_id)
    await hub.dashboards.delete(dashboard_id)


@manage.post("/{dashboard_id}/link", status_code=201)
async def create_link(dashboard_id: str, body: LinkIn, hub: HubDep) -> LinkCreatedOut:
    """A new display link (the old one stops working)."""
    _stored(hub, dashboard_id)
    token = await hub.dashboards.issue_token(dashboard_id, control=body.control)
    link = _link(hub.dashboards.token_info(dashboard_id))
    assert link is not None  # noqa: S101 - just issued
    return LinkCreatedOut(
        token=token, path=f"/display/dashboard/{dashboard_id}?token={token}", link=link
    )


@manage.delete("/{dashboard_id}/link", status_code=204)
async def revoke_link(dashboard_id: str, hub: HubDep) -> None:
    """Screens using the link lose access at once."""
    _stored(hub, dashboard_id)
    await hub.dashboards.revoke_token(dashboard_id)


# -- display side (session or display link) ---------------------------------------------

FONTS = resources.files("pixelhub.render") / "fonts"
TokenHeader = Annotated[str | None, Header(alias="x-dashboard-token", max_length=200)]
ActionId = Annotated[str, Path(pattern=ACTION_ID_PATTERN, max_length=40)]


def _grant(hub: Hub, dashboard_id: str, request: Request, token: str | None) -> Grant:
    grant = hub.dashboards.access(
        dashboard_id, signed_in=is_authenticated(request, hub), token=token
    )
    if grant is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "no access to this dashboard")
    return grant


@display.post("/{dashboard_id}/actions/{app_id}/{action_id}", dependencies=[Depends(csrf_guard)])
async def display_action(  # noqa: PLR0917 - FastAPI parameters
    dashboard_id: str,
    app_id: str,
    action_id: ActionId,
    request: Request,
    hub: HubDep,
    token: TokenHeader = None,
) -> DisplayActionOut:
    """An action button on a dashboard. Allowed signed in, with a display link issued with
    control, or on a public dashboard that allows control; only for apps it shows."""
    grant = _grant(hub, dashboard_id, request, token)
    if not grant.control:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "this screen may only watch")
    if app_id not in hub.dashboards.get(dashboard_id).dashboard.sources():
        raise HTTPException(status.HTTP_403_FORBIDDEN, "the dashboard does not show this app")
    try:
        await hub.run_action(app_id, action_id, source="dashboard")
    except UnknownActionError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except (ActionUnavailableError, ActionError, AppStartError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except RateLimitedError as exc:
        retry = str(max(1, round(exc.retry_after)))
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, str(exc), headers={"Retry-After": retry}
        ) from exc
    return DisplayActionOut(
        app=app_id, action=action_id, state=hub.registry.apps[app_id].plugin.state()
    )


@display.post(
    "/{dashboard_id}/takeover/dismiss", status_code=204, dependencies=[Depends(csrf_guard)]
)
def dismiss_takeover(
    dashboard_id: str, request: Request, hub: HubDep, token: TokenHeader = None
) -> None:
    """End the current event takeover (as Dismiss on the main display does)."""
    if not _grant(hub, dashboard_id, request, token).control:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "this screen may only watch")
    hub.dismiss_event()


@display.get("/fonts/{name}", include_in_schema=False)
def font(name: Literal["plex-sans-regular", "plex-sans-semibold"]) -> Response:
    """IBM Plex Sans (OFL, bundled for device layouts) for dashboards."""
    files = {
        "plex-sans-regular": "IBMPlexSans-Regular.ttf",
        "plex-sans-semibold": "IBMPlexSans-SemiBold.ttf",
    }
    return Response(
        (FONTS / files[name]).read_bytes(),
        media_type="font/ttf",
        headers={"Cache-Control": "public, max-age=604800"},
    )


@display.get("/basemap/{scale}", response_class=JSONResponse)
def dashboard_basemap(scale: Scale, request: Request) -> Response:
    """Bundled Natural Earth land, coastlines, borders and places at 110m or 50m."""
    headers = {"Vary": "Accept-Encoding"}
    encoding = choose_encoding(",".join(request.headers.getlist("accept-encoding")))
    if encoding is None:
        return Response(status_code=status.HTTP_406_NOT_ACCEPTABLE, headers=headers)
    body, etag = basemap_representation(scale, encoding)
    headers.update({"ETag": etag, "Cache-Control": "public, max-age=604800"})
    if matches_etag(",".join(request.headers.getlist("if-none-match")), etag):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    if encoding == "gzip":
        headers["Content-Encoding"] = encoding
    return Response(body, media_type="application/json", headers=headers)


# -- the state stream ------------------------------------------------------------------


def _takeover(hub: Hub) -> dict[str, Any] | None:
    interruption = hub.scheduler.status().interruption
    if interruption is None:
        return None
    event = interruption.event
    source = hub.registry.apps.get(event.source)
    return {
        "title": event.title,
        "detail": event.detail,
        "source": source.manifest.name if source is not None else interruption.trigger_name,
        "app": interruption.app,
        "priority": event.priority,
        "since": interruption.arrived.isoformat(),
        "until": interruption.until.isoformat(),
    }


def _display_message(hub: Hub) -> dict[str, Any]:
    status_ = hub.scheduler.status()
    return {
        "type": "display",
        "night": status_.night,
        "brightness": status_.brightness,
        "takeover": _takeover(hub),
    }


def _hello(hub: Hub, grant: Grant | None, dashboard: Dashboard | None) -> dict[str, Any]:
    return {
        "type": "hello",
        "protocol": STREAM_PROTOCOL,
        "server_time": hub.clock.now().isoformat(),
        "timezone": getattr(hub.timezone(), "key", None),
        "hour_format": hub.general.hour_format,
        "units": hub.general.units,
        "dashboard": None if dashboard is None else dashboard.model_dump(mode="json"),
        "access": None
        if grant is None
        else {"via": grant.via, "control": grant.control, "signed_in": grant.signed_in},
    }


def _signed_in(websocket: WebSocket, hub: Hub) -> bool:
    """The session counts only same-origin (a cross-site page cannot borrow it)."""
    origin = websocket.headers.get("origin")
    if origin is not None and not same_origin(origin, websocket):
        return False
    return is_authenticated(websocket, hub)


async def _close(websocket: WebSocket, reason: str) -> None:
    await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason=reason[:120])


@stream.websocket("/ws/dashboard")
async def dashboard_stream(websocket: WebSocket, hub: HubDep) -> None:
    """``?id=<id|default>&token=<display link>``: hello (the dashboard and what this viewer
    may do), the state of every source it uses, then changes only. ``id=preview`` (signed
    in): no dashboard; the editor sends ``{"type": "sources", "sources": [...]}``."""
    await websocket.accept()
    params = websocket.query_params
    token = params.get("token") or None
    signed_in = _signed_in(websocket, hub)
    preview = params.get("id") == "preview"
    if preview and not signed_in:
        await _close(websocket, "not authorised")
        return
    dashboard_id = None if preview else hub.dashboards.resolve(params.get("id"))
    grant: Grant | None = None
    if not preview:
        if dashboard_id is None:
            await _close(websocket, "no such dashboard")
            return
        grant = hub.dashboards.access(dashboard_id, signed_in=signed_in, token=token)
        if grant is None:
            await _close(websocket, "no access to this dashboard")
            return
    connection = _Connection(websocket, hub, dashboard_id, token, signed_in=signed_in)
    try:
        await connection.serve()
    except WebSocketDisconnect:
        log.debug("dashboard client disconnected")
    finally:
        await hub.dashboards.feeds.unsubscribe(connection.subscriber)


class _Connection:
    """One viewer: re-checks access and the dashboard on every change, forwards states."""

    def __init__(
        self,
        websocket: WebSocket,
        hub: Hub,
        dashboard_id: str | None,
        token: str | None,
        *,
        signed_in: bool,
    ) -> None:
        self.websocket, self.hub = websocket, hub
        self.dashboard_id, self.token, self.signed_in = dashboard_id, token, signed_in
        self.screen_id = websocket.query_params.get("id", "")
        self.start_page: str | None = None
        self.subscriber = Subscriber(public=False)
        self.sources: asyncio.Queue[list[str]] = asyncio.Queue(maxsize=4)
        self.revision = 0
        self.sent_display: dict[str, Any] | None = None
        self.seen_changes = hub.dashboards.changes.value
        self.checked_changes = self.seen_changes
        self.seen_display = hub.display.value

    async def serve(self) -> None:
        receiver = asyncio.create_task(
            _receive(self.websocket, self.sources, preview=self.dashboard_id is None)
        )
        loop = asyncio.get_running_loop()
        next_beat = loop.time() + HEARTBEAT_S
        try:
            while await self._refresh():
                waiters = self._waiters()
                timeout = max(0.0, next_beat - loop.time())
                done, _ = await asyncio.wait(
                    {*waiters, receiver}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED
                )
                for task in waiters:
                    if task not in done:
                        await cancel_and_wait(task)
                if receiver in done:
                    if (exc := receiver.exception()) is not None:
                        raise exc
                    return
                for task in done:
                    if not await self._handle(waiters[task], task.result()):
                        return
                if not done or loop.time() >= next_beat:
                    next_beat = loop.time() + HEARTBEAT_S
                    await self.websocket.send_json(
                        {"type": "ping", "t": self.hub.clock.now().isoformat()}
                    )
        finally:
            await cancel_and_wait(receiver)

    def _waiters(self) -> dict[asyncio.Task[Any], str]:
        service = self.hub.dashboards
        return {
            asyncio.create_task(self.subscriber.next()): "state",
            asyncio.create_task(service.changes.wait_change(self.seen_changes)): "changes",
            asyncio.create_task(self.hub.display.wait_change(self.seen_display)): "display",
            asyncio.create_task(self.sources.get()): "sources",
        }

    async def _handle(self, kind: str, result: Any) -> bool:  # noqa: ANN401 - per kind
        if kind == "state":
            for state in result:
                # A feed update and a revocation can become ready in the same wait.
                while self.hub.dashboards.changes.value != self.checked_changes:
                    if not await self._refresh():
                        return False
                if state["source"] in self.subscriber.sources:
                    await self.websocket.send_json(state)
        elif kind == "changes":
            self.seen_changes = result
        elif kind == "display":
            self.seen_display = result
        elif kind == "sources":
            await self.hub.dashboards.feeds.set_sources(self.subscriber, result)
        return True

    async def _refresh(self) -> bool:
        """Send what changed (dashboard, display state); False if access was revoked."""
        service = self.hub.dashboards
        self.checked_changes = service.changes.value
        if self.dashboard_id is None:
            if self.revision == 0:
                self.revision = 1
                await self.websocket.send_json(_hello(self.hub, None, None))
        else:
            screen = service.screen(self.screen_id)
            if self.screen_id.startswith("br_") and screen is None:
                await _close(self.websocket, "screen removed")
                return False
            switched = screen is not None and (
                screen.dashboard_id != self.dashboard_id or screen.page_id != self.start_page
            )
            if screen and switched:
                self.start_page = screen.page_id
                if self.dashboard_id != screen.dashboard_id:
                    await service.feeds.unsubscribe(self.subscriber)
                    self.dashboard_id = screen.dashboard_id
            grant = service.access(self.dashboard_id, signed_in=self.signed_in, token=self.token)
            if grant is None or (self.revision > 0 and grant.public and not self.subscriber.public):
                await _close(self.websocket, "access revoked")
                return False
            dashboard = service.get(self.dashboard_id).dashboard
            if (
                switched
                or dashboard.revision != self.revision
                or grant.public != self.subscriber.public
            ):
                self.revision = dashboard.revision
                if grant.public != self.subscriber.public:
                    await service.feeds.unsubscribe(self.subscriber)
                    self.subscriber.public = grant.public
                hello = _hello(self.hub, grant, dashboard)
                if screen:
                    hello["start_page"] = self.start_page
                await self.websocket.send_json(hello)
                await service.feeds.set_sources(self.subscriber, dashboard.sources())
        message = _display_message(self.hub)
        if message != self.sent_display:
            self.sent_display = message
            await self.websocket.send_json(message)
        return True


async def _receive(
    websocket: WebSocket, wanted: asyncio.Queue[list[str]], *, preview: bool
) -> None:
    """Client messages: only ``sources`` (preview connections). Returns on disconnect."""
    while True:
        message = await websocket.receive()
        if message["type"] == "websocket.disconnect":
            return
        if not preview or "text" not in message:
            continue
        try:
            data = json.loads(message["text"])
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        sources = data.get("sources")
        if data.get("type") == "sources" and isinstance(sources, list):
            clean: dict[str, None] = {}
            for source in sources:
                if isinstance(source, str) and len(source) <= MAX_SOURCE_ID_LENGTH:
                    clean[source] = None
                    if len(clean) >= MAX_PREVIEW_SOURCES:
                        break
            if wanted.full():
                wanted.get_nowait()
            wanted.put_nowait(list(clean))
