"""``/ws/display``: the read-only virtual matrix stream.

Protocol (version 1):

1. Server sends text JSON
   ``{"type": "hello", "protocol": 1, "width": W, "height": H, "app": ID, "brightness": B}``.
2. Server sends binary frames of exactly ``W * H * 3`` bytes (RGB888, row-major):
   the latest frame on connect, then one per change.

Query parameters: ``app`` (default: the display's active app), ``w`` and ``h``
(default: the display's geometry; each 8..512). Invalid parameters, an unknown
app or a size the app cannot render close the socket with code 1008 and a
reason. Server shutdown closes with 1001. Messages from the client are ignored.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from pixelhub.api.hub import HubDep
from pixelhub.api.schemas import PROTOCOL_VERSION
from pixelhub.config import MAX_DISPLAY_SIZE, MIN_DISPLAY_SIZE
from pixelhub.displays import VirtualDisplay
from pixelhub.engine import EngineClosedError, UnsupportedGeometryError
from pixelhub.registry import UnknownAppError

if TYPE_CHECKING:
    from starlette.datastructures import QueryParams

log = logging.getLogger(__name__)
router = APIRouter()

CLOSE_POLICY = status.WS_1008_POLICY_VIOLATION
CLOSE_GOING_AWAY = status.WS_1001_GOING_AWAY
MAX_REASON_BYTES = 123  # RFC 6455 limit for a close reason


class _BadRequestError(ValueError):
    pass


def _size(params: QueryParams, name: str, default: int) -> int:
    raw = params.get(name)
    if raw is None:
        return default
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
    display_settings = hub.settings.display
    try:
        app_id = websocket.query_params.get("app") or hub.active_app
        width = _size(websocket.query_params, "w", display_settings.width)
        height = _size(websocket.query_params, "h", display_settings.height)
        display = VirtualDisplay(width, height)
        attachment = hub.engine.attach(app_id, width, height, display)
    except (_BadRequestError, UnknownAppError, UnsupportedGeometryError) as exc:
        await _close(websocket, CLOSE_POLICY, str(exc))
        return
    except EngineClosedError:
        await _close(websocket, CLOSE_GOING_AWAY, "server shutting down")
        return

    try:
        await websocket.send_json(
            {
                "type": "hello",
                "protocol": PROTOCOL_VERSION,
                "width": width,
                "height": height,
                "app": app_id,
                "brightness": hub.engine.brightness,
            }
        )
        if await _stream(websocket, display):
            await _close(websocket, CLOSE_GOING_AWAY, "server shutting down")
    except WebSocketDisconnect:
        log.debug("display client disconnected")
    finally:
        await hub.engine.detach(attachment)


async def _stream(websocket: WebSocket, display: VirtualDisplay) -> bool:
    """Send frames until the client leaves (False) or the session ends (True)."""

    async def send() -> None:
        async for frame in display.frames():
            await websocket.send_bytes(frame.data)

    async def drain() -> None:
        while (await websocket.receive())["type"] != "websocket.disconnect":
            pass

    sender = asyncio.create_task(send())
    receiver = asyncio.create_task(drain())
    try:
        done, _ = await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (sender, receiver):
            task.cancel()
    # Wait (not gather) so a cancellation of this handler propagates unchanged.
    await asyncio.wait({sender, receiver})
    for task in done:
        if (exc := task.exception()) is not None:
            raise exc  # e.g. WebSocketDisconnect while sending
    return sender in done and receiver not in done
