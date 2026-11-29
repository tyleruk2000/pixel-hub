"""A small WebSocket client on ``wsproto`` (already a dependency) and asyncio streams.

The host is resolved and checked by the SSRF guard (``resolve_safe``) and the
socket connects to the validated address, with TLS SNI and certificate checks
against the original host name, so there is no second lookup to rebind.
Messages are text JSON, at most ``MAX_MESSAGE`` bytes each.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import ssl
from typing import TYPE_CHECKING

import httpx
from wsproto import ConnectionType, WSConnection
from wsproto.events import (
    AcceptConnection,
    BytesMessage,
    CloseConnection,
    Ping,
    RejectConnection,
    Request,
    TextMessage,
)
from wsproto.utilities import LocalProtocolError

from pixelhub.providers.netguard import Resolver, resolve_safe, system_resolver

if TYPE_CHECKING:
    from pydantic import JsonValue

MAX_MESSAGE = 4_000_000
"""Home Assistant's first ``subscribe_entities`` event carries every watched state."""
READ_CHUNK = 65_536


class WebSocketClosedError(ConnectionError):
    pass


class WebSocket:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._reader = reader
        self._writer = writer
        self._ws = WSConnection(ConnectionType.CLIENT)
        self._pending: list[str] = []
        self._buffer: list[str] = []
        self._size = 0
        self.closed = False

    @classmethod
    async def connect(
        cls,
        url: str,
        *,
        allow_private: bool,
        verify_tls: bool = True,
        resolver: Resolver = system_resolver,
        timeout: float = 10.0,  # noqa: ASYNC109 - bounds connect and handshake together
    ) -> WebSocket:
        parsed = httpx.URL(url)
        secure = parsed.scheme == "wss"
        http_url = parsed.copy_with(scheme="https" if secure else "http")
        addresses = await resolve_safe(http_url, allow_private=allow_private, resolver=resolver)
        port = parsed.port or (443 if secure else 80)
        context: ssl.SSLContext | None = None
        if secure:
            context = ssl.create_default_context()
            if not verify_tls:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
        async with asyncio.timeout(timeout):
            reader, writer = await asyncio.open_connection(
                str(addresses[0]),
                port,
                ssl=context,
                server_hostname=parsed.host if secure else None,
                limit=READ_CHUNK,
            )
            socket = cls(reader, writer)
            host = parsed.host if parsed.port is None else f"{parsed.host}:{parsed.port}"
            await socket._handshake(host, parsed.raw_path.decode() or "/")
        return socket

    async def _handshake(self, host: str, target: str) -> None:
        self._writer.write(self._ws.send(Request(host=host, target=target)))
        await self._writer.drain()
        while True:
            data = await self._reader.read(READ_CHUNK)
            if not data:
                raise WebSocketClosedError("the server closed the connection during the handshake")
            self._ws.receive_data(data)
            for event in self._ws.events():
                if isinstance(event, AcceptConnection):
                    return
                if isinstance(event, RejectConnection):
                    raise WebSocketClosedError(
                        f"the server refused the WebSocket (HTTP {event.status_code})"
                    )

    async def send(self, message: JsonValue) -> None:
        if self.closed:
            raise WebSocketClosedError("the connection is closed")
        self._writer.write(self._ws.send(TextMessage(data=json.dumps(message))))
        await self._writer.drain()

    async def recv(self) -> JsonValue:
        """The next text message, parsed as JSON."""
        await self._handle_events()  # data that arrived with an earlier read
        while not self._pending:
            if self.closed:
                raise WebSocketClosedError("the connection is closed")
            data = await self._reader.read(READ_CHUNK)
            if not data:
                self.closed = True
                raise WebSocketClosedError("the server closed the connection")
            self._ws.receive_data(data)
            await self._handle_events()
        value: JsonValue = json.loads(self._pending.pop(0))
        return value

    async def _handle_events(self) -> None:
        for event in self._ws.events():
            if isinstance(event, TextMessage):
                self._size += len(event.data)
                if self._size > MAX_MESSAGE:
                    raise WebSocketClosedError("a message exceeded the size limit")
                self._buffer.append(event.data)
                if event.message_finished:
                    self._pending.append("".join(self._buffer))
                    self._buffer.clear()
                    self._size = 0
            elif isinstance(event, BytesMessage):
                continue
            elif isinstance(event, Ping):
                self._writer.write(self._ws.send(event.response()))
            elif isinstance(event, CloseConnection):
                self.closed = True
                with contextlib.suppress(LocalProtocolError):
                    self._writer.write(self._ws.send(event.response()))
        await self._writer.drain()

    async def close(self) -> None:
        if not self.closed:
            self.closed = True
            with contextlib.suppress(OSError, LocalProtocolError):
                self._writer.write(self._ws.send(CloseConnection(code=1000)))
                await self._writer.drain()
        self._writer.close()
        with contextlib.suppress(OSError, TimeoutError):
            await asyncio.wait_for(self._writer.wait_closed(), 2)
