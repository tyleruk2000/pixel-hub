"""The sim telemetry ingest, ``/api/bridge/v1`` (docs/sim-bridge.md).

Separate from the management API like the device API: a bridge token in the
``Authorization: Bearer`` header (never in the URL), no cookies, no CSRF, JSON
errors with a stable ``code``. The token is accepted here and nowhere else, and
nothing here can change PixelHub's settings or read data back.

* ``GET /api/bridge/v1/info`` (public): confirms a typed or discovered URL.
* ``GET /api/bridge/v1/stream`` (WebSocket): one message per text frame.
* ``POST /api/bridge/v1/messages``: ``{"messages": [...]}``, the fallback.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math

from fastapi import APIRouter, Request, WebSocket
from fastapi.responses import JSONResponse
from starlette.websockets import WebSocketDisconnect

from pixelhub import __version__
from pixelhub.api.deps import HubDep, client_id
from pixelhub.integrations.simbridge.protocol import (
    MAX_BATCH,
    MAX_BATCH_BYTES,
    MAX_MESSAGE_BYTES,
    PROTOCOL_VERSION,
    Batch,
    MessageError,
    parse_message,
)
from pixelhub.integrations.simbridge.service import (
    KIND_LIMITS,
    MAX_INVALID_STREAK,
    AuthError,
    SimBridgeService,
)

log = logging.getLogger(__name__)
BASE_PATH = "/api/bridge/v1"
router = APIRouter(prefix=BASE_PATH, tags=["sim bridge"])

CLOSE_PROTOCOL = 4000
CLOSE_REVOKED = 4001
CLOSE_TOO_MANY = 4002


def _error(status: int, code: str, detail: str, retry_after: float | None = None) -> JSONResponse:
    body: dict[str, object] = {"detail": detail, "code": code}
    headers: dict[str, str] = {}
    if retry_after is not None:
        seconds = max(1, math.ceil(retry_after))
        body["retry_after_s"] = seconds
        headers["Retry-After"] = str(seconds)
    return JSONResponse(body, status_code=status, headers=headers)


def _service(hub: HubDep) -> SimBridgeService:
    service: SimBridgeService = hub.sim_bridge
    return service


def limits() -> dict[str, object]:
    return {
        "max_message_bytes": MAX_MESSAGE_BYTES,
        "max_batch": MAX_BATCH,
        "rates": {kind: rate for kind, (rate, _burst) in KIND_LIMITS.items()},
    }


@router.get("/info")
async def info() -> JSONResponse:
    return JSONResponse(
        {"server": "pixelhub", "version": __version__, "protocol": PROTOCOL_VERSION, **limits()}
    )


@router.post("/messages")
async def messages(request: Request, hub: HubDep) -> JSONResponse:
    service = _service(hub)
    try:
        token_id = service.authenticate(request.headers.get("authorization"), client_id(request))
    except AuthError as exc:
        return _error(exc.status, exc.code, exc.detail, exc.retry_after)
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        return _error(415, "unsupported_media_type", "send Content-Type: application/json")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BATCH_BYTES:
            return _error(413, "too_large", f"body larger than {MAX_BATCH_BYTES} bytes")
    try:
        batch = Batch.model_validate_json(bytes(body))
    except ValueError:
        return _error(422, "bad_batch", f'send {{"messages": [...]}} with 1-{MAX_BATCH} messages')
    counts = {"accepted": 0, "dropped": 0, "invalid": 0}
    errors: list[str] = []
    link = service.link(token_id)
    for raw in batch.messages:
        if len(json.dumps(raw, separators=(",", ":"))) > MAX_MESSAGE_BYTES:
            counts["invalid"] += 1
            errors.append("message too large")
            continue
        try:
            message = parse_message(raw)
        except MessageError as exc:
            counts["invalid"] += 1
            link.invalid += 1
            link.last_error = str(exc)
            errors.append(str(exc))
            continue
        counts[service.ingest(token_id, message, transport="http")] += 1
    return JSONResponse({**counts, "errors": errors[:3]})


@router.websocket("/stream")
async def stream(websocket: WebSocket, hub: HubDep) -> None:
    service = _service(hub)
    try:
        token_id = service.authenticate(
            websocket.headers.get("authorization"), client_id(websocket)
        )
    except AuthError as exc:
        await _deny(websocket, _error(exc.status, exc.code, exc.detail, exc.retry_after))
        return
    if not service.open_socket(token_id, client_id(websocket)):
        await _deny(websocket, _error(409, "too_many_connections", "this token is already in use"))
        return
    try:
        await websocket.accept()
        await websocket.send_text(
            json.dumps({"type": "welcome", "protocol": PROTOCOL_VERSION, **limits()})
        )
        code = await _serve(websocket, service, token_id)
    except WebSocketDisconnect:
        return
    finally:
        service.close_socket(token_id)
    with contextlib.suppress(Exception):
        await websocket.close(code=code)


async def _deny(websocket: WebSocket, response: JSONResponse) -> None:
    try:
        await websocket.send_denial_response(response)
    except RuntimeError:
        await websocket.close(code=1008)


async def _serve(websocket: WebSocket, service: SimBridgeService, token_id: str) -> int:
    revoked = asyncio.create_task(service.revoked_signal(token_id).wait())
    streak = 0
    try:
        while True:
            receive = asyncio.create_task(websocket.receive())
            done, _ = await asyncio.wait({receive, revoked}, return_when=asyncio.FIRST_COMPLETED)
            if revoked in done:
                receive.cancel()
                return CLOSE_REVOKED
            message = receive.result()
            if message["type"] == "websocket.disconnect":
                raise WebSocketDisconnect(message.get("code", 1000))
            text = message.get("text")
            if text is None:
                return CLOSE_PROTOCOL
            outcome = service.ingest_text(token_id, text, transport="websocket")
            streak = streak + 1 if outcome == "invalid" else 0
            if streak >= MAX_INVALID_STREAK:
                log.warning("sim bridge %s: closing after %d invalid messages", token_id, streak)
                return CLOSE_PROTOCOL
    finally:
        revoked.cancel()
