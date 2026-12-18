"""WebSockets: ``/ws/display`` (public, read-only) and ``/ws/events`` (session required).

``/ws/display`` protocol (version 1):

1. Server sends text JSON
   ``{"type": "hello", "protocol": 1, "width": W, "height": H, "app": ID, "brightness": B}``.
2. Server sends binary frames of exactly ``W * H * 3`` bytes (RGB888, row-major):
   the latest frame on connect, then one per change.
3. Whenever the app, geometry or brightness changes, the server sends a new
   hello, and the frames that follow match it.

Without ``app`` the client follows the main display. With ``app`` it previews that app
and does not follow switches. ``monitor=1`` marks a preview embedded in the
management UI: it is listed separately and raises no connect events. ``w``
and ``h`` (8..512 each) override the size; otherwise the display's upright
size is used and followed. Invalid
parameters, an unknown app or a size the app cannot render close the socket
with code 1008 and a reason. Server shutdown closes with 1001. Messages from
the client are ignored.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from pixelhub.api import emulator
from pixelhub.api.deps import HubDep, client_id, is_authenticated, same_origin
from pixelhub.api.schemas import PROTOCOL_VERSION
from pixelhub.core.clients import ClientKind
from pixelhub.displays import VirtualDisplay
from pixelhub.engine import EngineClosedError, UnsupportedGeometryError
from pixelhub.engine.tasks import cancel_and_wait
from pixelhub.registry import UnknownAppError
from pixelhub.settings import MAX_DISPLAY_SIZE, MIN_DISPLAY_SIZE

if TYPE_CHECKING:
    from starlette.datastructures import QueryParams

    from pixelhub.core.hub import DisplayState, Hub
    from pixelhub.engine import Attachment

log = logging.getLogger(__name__)
router = APIRouter()

CLOSE_POLICY = status.WS_1008_POLICY_VIOLATION
CLOSE_GOING_AWAY = status.WS_1001_GOING_AWAY
MAX_REASON_BYTES = 123  # RFC 6455 limit for a close reason


class _BadRequestError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class _Request:
    app: str | None
    width: int | None
    height: int | None

    def target(self, state: DisplayState) -> _Target:
        return _Target(
            self.app or state.app,
            self.width or state.width,
            self.height or state.height,
            state.brightness,
        )


@dataclass(frozen=True, slots=True)
class _Target:
    app: str
    width: int
    height: int
    brightness: int

    def hello(self) -> dict[str, object]:
        return {
            "type": "hello",
            "protocol": PROTOCOL_VERSION,
            "width": self.width,
            "height": self.height,
            "app": self.app,
            "brightness": self.brightness,
        }


def _size(params: QueryParams, name: str) -> int | None:
    raw = params.get(name)
    if raw is None:
        return None
    try:
        value = int(raw)
    except ValueError:
        value = -1
    if not MIN_DISPLAY_SIZE <= value <= MAX_DISPLAY_SIZE:
        raise _BadRequestError(
            f"{name} must be an integer from {MIN_DISPLAY_SIZE} to {MAX_DISPLAY_SIZE}"
        )
    return value


async def _close(websocket: WebSocket, code: int, reason: str) -> None:
    encoded = reason.encode()[:MAX_REASON_BYTES]
    await websocket.close(code=code, reason=encoded.decode(errors="ignore"))


@router.websocket("/ws/display")
async def display_stream(websocket: WebSocket, hub: HubDep) -> None:
    await websocket.accept()
    params = websocket.query_params
    if params.get("target") or params.get("profile"):
        await _device_preview(websocket, hub, params)
        return
    try:
        request = _Request(params.get("app") or None, _size(params, "w"), _size(params, "h"))
        if request.app is not None:
            hub.registry.get(request.app)  # previews are for catalogue apps only
        target = request.target(hub.display.value)
        hub.engine.check(target.app, target.width, target.height)
    except (_BadRequestError, UnknownAppError, UnsupportedGeometryError) as exc:
        await _close(websocket, CLOSE_POLICY, str(exc))
        return

    kind: ClientKind = (
        "monitor" if params.get("monitor") == "1" else "preview" if request.app else "main"
    )
    client = hub.clients.connect(
        kind=kind,
        app=request.app,
        address=client_id(websocket),
        user_agent=websocket.headers.get("user-agent", ""),
        at=hub.clock.now(),
    )
    if client.kind == "main":
        hub.events.emit("display.connected", f"Display client connected from {client.address}")
    try:
        await _serve(websocket, hub, request)
    except WebSocketDisconnect:
        log.debug("display client disconnected")
    finally:
        hub.clients.disconnect(client)
        if client.kind == "main":
            hub.events.emit(
                "display.disconnected", f"Display client disconnected from {client.address}"
            )


async def _device_preview(websocket: WebSocket, hub: Hub, params: QueryParams) -> None:
    """``?target=`` streams a managed display; ``?profile=`` a display that exists only here."""
    target_id = params.get("target")
    client = hub.clients.connect(
        kind="monitor" if params.get("monitor") == "1" else "preview",
        app=target_id or params.get("profile"),
        address=client_id(websocket),
        user_agent=websocket.headers.get("user-agent", ""),
        at=hub.clock.now(),
    )
    try:
        if target_id:
            runtime = hub.targets.get(target_id)
            if runtime is None:
                await _close(websocket, CLOSE_POLICY, f"unknown display {target_id!r}")
                return
            await emulator.stream_runtime(websocket, hub, runtime)
            return
        try:
            preview = emulator.preview_target(hub, params)
        except emulator.PreviewError as exc:
            await _close(websocket, CLOSE_POLICY, str(exc))
            return
        async with hub.targets.transient(preview) as runtime:
            await emulator.stream_runtime(websocket, hub, runtime)
    finally:
        hub.clients.disconnect(client)


async def _serve(websocket: WebSocket, hub: Hub, request: _Request) -> None:
    """Stream frames, re-attaching and re-sending hello whenever the target changes."""
    disconnected = asyncio.create_task(_drain(websocket))
    attachment: Attachment | None = None
    try:
        state = hub.display.value
        target = request.target(state)
        current: _Target | None = None
        while True:
            if current is None or (current.app, current.width, current.height) != (
                target.app,
                target.width,
                target.height,
            ):
                display = VirtualDisplay(target.width, target.height)
                try:
                    new = hub.engine.attach(target.app, target.width, target.height, display)
                except (UnsupportedGeometryError, UnknownAppError) as exc:
                    await _close(websocket, CLOSE_POLICY, str(exc))
                    return
                except EngineClosedError:
                    await _close(websocket, CLOSE_GOING_AWAY, "server shutting down")
                    return
                if attachment is not None:
                    await hub.engine.detach(attachment)
                attachment = new
            current = target
            await _send_after_accept(websocket, target.hello())
            while target == current:
                outcome = await _stream_until_change(websocket, display, disconnected, hub, state)
                if outcome is None:
                    return
                state = outcome
                target = request.target(state)
    finally:
        if attachment is not None:
            await hub.engine.detach(attachment)
        await cancel_and_wait(disconnected)


async def _stream_until_change(
    websocket: WebSocket,
    display: VirtualDisplay,
    disconnected: asyncio.Task[None],
    hub: Hub,
    state: DisplayState,
) -> DisplayState | None:
    """Send frames until the display state changes (returns it) or the stream ends (None)."""

    async def send() -> None:
        async for frame in display.frames():
            await websocket.send_bytes(frame.data)

    sender = asyncio.create_task(send())
    changed = asyncio.create_task(hub.display.wait_change(state))
    try:
        await asyncio.wait({sender, changed, disconnected}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (sender, changed):
            task.cancel()
        await asyncio.wait({sender, changed})
    if disconnected.done():
        if (exc := disconnected.exception()) is not None:
            raise exc
        return None
    if not sender.cancelled():
        if (exc := sender.exception()) is not None:
            raise exc  # e.g. WebSocketDisconnect while sending
        await _close(websocket, CLOSE_GOING_AWAY, "server shutting down")
        return None
    return changed.result()


async def _send_after_accept(websocket: WebSocket, payload: dict[str, object]) -> None:
    """wsproto can skip the handshake if the transport closes during accept()."""
    try:
        await websocket.send_json(payload)
    except RuntimeError as exc:
        # Both callers have already awaited accept(). Only this pre-handshake
        # rejection of the first write is equivalent to an abandoned socket.
        if str(exc) != (
            "Expected ASGI message 'websocket.accept', 'websocket.close' "
            "or 'websocket.http.response.start' but got 'websocket.send'."
        ):
            raise
        raise WebSocketDisconnect(code=status.WS_1006_ABNORMAL_CLOSURE) from exc


async def _drain(websocket: WebSocket) -> None:
    while (await websocket.receive())["type"] != "websocket.disconnect":
        pass


@router.websocket("/ws/events")
async def event_stream(websocket: WebSocket, hub: HubDep) -> None:
    """Live events for the management UI: a ``snapshot`` of recent events, then one
    ``event`` message per new or updated entry. Requires a session and same-origin."""
    origin = websocket.headers.get("origin")
    if (origin is not None and not same_origin(origin, websocket)) or not is_authenticated(
        websocket, hub
    ):
        await websocket.close(code=CLOSE_POLICY, reason="not authorised")
        return
    await websocket.accept()
    queue = hub.events.subscribe()
    disconnected = asyncio.create_task(_drain(websocket))
    try:
        recent = [event.model_dump(mode="json") for event in hub.events.recent()]
        await _send_after_accept(websocket, {"type": "snapshot", "events": recent})
        while True:
            getter = asyncio.create_task(queue.get())
            await asyncio.wait({getter, disconnected}, return_when=asyncio.FIRST_COMPLETED)
            if disconnected.done():
                await cancel_and_wait(getter)
                return
            event = getter.result()
            await websocket.send_json({"type": "event", "event": event.model_dump(mode="json")})
    except WebSocketDisconnect:
        log.debug("event client disconnected")
    finally:
        hub.events.unsubscribe(queue)
        await cancel_and_wait(disconnected)
