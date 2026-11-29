"""The device push stream, ``GET /api/device/v1/ws`` (docs/display-protocol.md §6).

Token in the ``Authorization`` header of the upgrade (never in the URL),
subprotocol ``pixelhub.device.v1``, hello within 10 s, then welcome, config and
a keyframe. Frames go out as chunked binary messages under credit-based
backpressure (``PushStream``); text messages carry acks, input, status,
commands and config. WebSocket pings are uvicorn's (``ws_ping_interval``).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, WebSocket
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from pixelhub.api.deps import HubDep, client_id
from pixelhub.api.device import error_response
from pixelhub.devices.protocol import (
    BASE_PATH,
    SUBPROTOCOL,
    WS_TEXT_LIMIT,
    ProtocolError,
    WsAck,
    WsCommandResult,
    WsHello,
    WsInput,
    WsStatus,
    load_json,
    parse_input,
    parse_status,
)
from pixelhub.devices.push import ACK_TIMEOUT_S, PushStream, StreamSettings
from pixelhub.engine.tasks import cancel_and_wait

if TYPE_CHECKING:
    from pixelhub.core.devices import DeviceService, PushHandle
    from pixelhub.core.hub import Hub
    from pixelhub.core.targets import TargetRuntime
    from pixelhub.devices.link import DeviceLink

log = logging.getLogger(__name__)
router = APIRouter(prefix=BASE_PATH)

HELLO_TIMEOUT_S = 10.0
MAX_CREDITS = 4
CLOSE_PROTOCOL = 4000
CLOSE_ACK_TIMEOUT = 4002


class _ProtocolCloseError(Exception):
    def __init__(self, code: str, detail: str, close: int = CLOSE_PROTOCOL) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.close = close


async def _deny(websocket: WebSocket, exc: ProtocolError) -> None:
    """Refuse the upgrade with an HTTP status and JSON body; plain 403 where unsupported."""
    try:
        await websocket.send_denial_response(error_response(exc))
    except RuntimeError:
        await websocket.close(code=1008)


def _admit(websocket: WebSocket, service: DeviceService) -> TargetRuntime:
    """Checks before the upgrade: token, subprotocol, mode, connection rate (§6.1)."""
    runtime = service.authenticate(websocket.headers.get("authorization"), client_id(websocket))
    offered = websocket.headers.get("sec-websocket-protocol", "").split(",")
    if SUBPROTOCOL not in (p.strip() for p in offered):
        raise ProtocolError(400, "bad_subprotocol", f"offer subprotocol {SUBPROTOCOL}")
    if service.choice(runtime).mode != "push":
        raise ProtocolError(409, "wrong_mode", "this display is configured for pull")
    service.limit(runtime, "ws")
    return runtime


@router.websocket("/ws")
async def push_stream(websocket: WebSocket, hub: HubDep) -> None:
    service = hub.devices
    try:
        runtime = _admit(websocket, service)
    except ProtocolError as exc:
        await _deny(websocket, exc)
        return
    await websocket.accept(subprotocol=SUBPROTOCOL)
    handle = service.open_socket(runtime)
    session = _Session(websocket, hub, runtime, handle)
    try:
        await session.run()
    finally:
        service.close_socket(runtime, handle)


class _Session:
    def __init__(
        self, websocket: WebSocket, hub: Hub, runtime: TargetRuntime, handle: PushHandle
    ) -> None:
        self.ws = websocket
        self.hub = hub
        self.service: DeviceService = hub.devices
        self.runtime = runtime
        self.handle = handle
        self.lock = asyncio.Lock()
        self.stream: PushStream | None = None
        self.max_message_bytes = 0

    @property
    def link(self) -> DeviceLink:
        link = self.runtime.link
        if link is None:  # revoked meanwhile: the handle is closing with 4001
            raise _ProtocolCloseError("token_revoked", "device token revoked", 4001)
        return link

    async def run(self) -> None:
        code, reason = 1000, ""
        try:
            await self._start()
            await self._serve()
        except _ProtocolCloseError as exc:
            code, reason = exc.close, exc.detail
            if exc.close in (CLOSE_PROTOCOL, CLOSE_ACK_TIMEOUT):
                with contextlib.suppress(Exception):
                    await self._send_json({"type": "error", "code": exc.code, "detail": exc.detail})
        except WebSocketDisconnect:
            return
        if self.handle.close_code is not None:
            code = self.handle.close_code
        with contextlib.suppress(Exception):
            await self.ws.close(code=code, reason=reason[:120])

    async def _receive_text(self) -> dict[str, Any]:
        message = await self.ws.receive()
        if message["type"] == "websocket.disconnect":
            raise WebSocketDisconnect(message.get("code", 1000))
        text = message.get("text")
        if text is None:
            raise _ProtocolCloseError("protocol_error", "devices send text messages only")
        if len(text.encode()) > WS_TEXT_LIMIT:
            raise _ProtocolCloseError("too_large", "text message larger than 4 KiB")
        try:
            return load_json(text.encode(), WS_TEXT_LIMIT)
        except ProtocolError as exc:
            raise _ProtocolCloseError("protocol_error", exc.detail) from exc

    async def _send_json(self, message: dict[str, Any]) -> None:
        text = json.dumps(message, separators=(",", ":"))
        limit = min(16 * 1024, self.max_message_bytes or 16 * 1024)
        if len(text.encode()) > limit:
            log.warning("dropping a %d-byte message to %s", len(text), self.runtime.id)
            return
        async with self.lock:
            await self.ws.send_text(text)

    async def _start(self) -> None:
        try:
            async with asyncio.timeout(HELLO_TIMEOUT_S):
                raw = await self._receive_text()
        except TimeoutError as exc:
            raise _ProtocolCloseError("protocol_error", "no hello within 10 s") from exc
        try:
            hello = WsHello.model_validate(raw)
        except ValidationError as exc:
            raise _ProtocolCloseError("protocol_error", "bad hello") from exc
        caps = self.runtime.capabilities
        window = min(hello.credits, MAX_CREDITS)
        self.max_message_bytes = min(hello.max_message_bytes, caps.transport.max_message_bytes)
        link = self.link
        link.note(
            self.hub.clock.now(), f"push session from {link.address} ({hello.firmware_version})"
        )
        await self._send_json(
            {
                "type": "welcome",
                "protocol": 1,
                "server_id": self.service.server_id,
                "session_id": f"ws_{secrets.token_hex(4)}",
                "heartbeat_s": 20,
                "ack_timeout_s": int(ACK_TIMEOUT_S),
                "credits": window,
                "max_message_bytes": self.max_message_bytes,
            }
        )
        if hello.config_version != self.runtime.target.config_version:
            await self._send_json(
                {"type": "config", "config": self.service.config_document(self.runtime)}
            )
        self.stream = PushStream(
            self._settings(),
            window=window,
            next_frame_id=link.next_frame_id,
            monotonic=self.service.monotonic,
        )
        for command in link.pending_commands(self.hub.clock.now()):
            await self._send_json({"type": "command", **command.document()})

    def _settings(self) -> StreamSettings:
        choice = self.service.choice(self.runtime)
        return StreamSettings(
            choice.format,
            choice.compression,
            choice.window_bits,
            self.max_message_bytes,
            choice.max_frame_rate,
            eink=self.runtime.capabilities.technology == "eink",
        )

    async def _serve(self) -> None:
        tasks = [
            asyncio.create_task(self._reader()),
            asyncio.create_task(self._writer()),
            asyncio.create_task(self._feeder()),
            asyncio.create_task(self._control()),
            asyncio.create_task(self._watchdog()),
        ]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                await cancel_and_wait(task)
        for task in done:
            if not task.cancelled() and (exc := task.exception()) is not None:
                raise exc

    async def _reader(self) -> None:
        assert self.stream is not None  # noqa: S101
        while True:
            raw = await self._receive_text()
            link = self.link
            now = self.hub.clock.now()
            link.contact(now, None)
            kind = raw.get("type")
            try:
                if kind == "ack":
                    ack = WsAck.model_validate(raw)
                    self.stream.ack(ack.frame_id, error=ack.result == "error")
                    if ack.result == "error":
                        link.note(now, f"frame {ack.frame_id} not shown: {ack.error}")
                elif kind == "input":
                    WsInput.model_validate(raw)
                    if link.limited("input_messages") is None:
                        self.service.input(self.runtime, parse_input(raw))
                elif kind == "status":
                    report = parse_status(WsStatus.model_validate(raw).status)
                    self.service.status(self.runtime, report)
                elif kind == "command_result":
                    result = WsCommandResult.model_validate(raw)
                    link.command_done(result.id)
                    link.note(now, f"command {result.id}: {result.result}")
                # Unknown types are ignored (§6.3).
            except (ValidationError, ProtocolError) as exc:
                raise _ProtocolCloseError("protocol_error", f"bad {kind} message") from exc

    async def _writer(self) -> None:
        stream = self.stream
        assert stream is not None  # noqa: S101
        while True:
            outgoing = await stream.next_frame()
            async with self.lock:
                for message in outgoing.messages:
                    await stream.pace(len(message))
                    await self.ws.send_bytes(message)
            stream.sent()
            link = self.link
            link.frames_sent += 1
            link.bytes_sent += outgoing.size
            link.last_frame_at = self.hub.clock.now()

    async def _feeder(self) -> None:
        stream = self.stream
        assert stream is not None  # noqa: S101
        while True:
            seen = self.runtime.frames.value
            image = self.runtime.native_image()
            if image is not None:
                stream.offer(image)
            await self.runtime.frames.wait_change(seen)

    async def _control(self) -> None:
        stream = self.stream
        assert stream is not None  # noqa: S101
        while True:
            getter = asyncio.ensure_future(self.handle.control.get())
            closing = asyncio.ensure_future(self.handle.closing.wait())
            try:
                await asyncio.wait({getter, closing}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                getter.cancel()
                closing.cancel()
            if self.handle.close_code is not None:
                return
            message = getter.result()
            await self._send_json(message)
            if message.get("type") == "config":
                stream.reconfigure(self._settings())

    async def _watchdog(self) -> None:
        """§6.6: no ack within ``ack_timeout_s`` of a frame's last chunk closes with 4002."""
        stream = self.stream
        assert stream is not None  # noqa: S101
        monotonic = self.service.monotonic
        while True:
            stream.changed.clear()
            deadline = stream.ack_deadline()
            if deadline is None:
                await stream.changed.wait()
                continue
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise _ProtocolCloseError("ack_timeout", "no ack in time", CLOSE_ACK_TIMEOUT)
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(remaining):
                    await stream.changed.wait()
