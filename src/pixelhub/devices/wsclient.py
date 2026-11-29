"""A small blocking WebSocket client (wsproto over a socket) for the virtual device.

Enough of RFC 6455 for the device protocol: an ``Authorization`` header and a
subprotocol on the upgrade, text and binary messages, automatic pongs, and the
HTTP status of a refused upgrade. Messages are capped at ``max_message_bytes``.
"""

from __future__ import annotations

import socket
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from wsproto import ConnectionType, WSConnection
from wsproto.events import (
    AcceptConnection,
    BytesMessage,
    CloseConnection,
    Ping,
    RejectConnection,
    RejectData,
    Request,
    TextMessage,
)

READ_SIZE = 65536


class WebSocketClosedError(ConnectionError):
    def __init__(self, code: int, reason: str = "") -> None:
        super().__init__(f"websocket closed: {code} {reason}".strip())
        self.code = code
        self.reason = reason


class HandshakeRefusedError(ConnectionError):
    def __init__(self, status: int, body: bytes) -> None:
        super().__init__(f"websocket upgrade refused: HTTP {status}")
        self.status = status
        self.body = body


@dataclass
class WebSocketClient:
    sock: socket.socket
    conn: WSConnection
    max_message_bytes: int
    subprotocol: str | None = None
    _parts: list[bytes | str] = field(default_factory=list)
    _size: int = 0

    @classmethod
    def connect(
        cls,
        url: str,
        *,
        headers: dict[str, str],
        subprotocols: list[str],
        max_message_bytes: int,
        timeout: float = 15.0,
    ) -> WebSocketClient:
        parts = urlsplit(url)
        host = parts.hostname or "localhost"
        port = parts.port or (443 if parts.scheme == "wss" else 80)
        if parts.scheme != "ws":
            raise ValueError("only ws:// URLs are supported by the virtual device")
        sock = socket.create_connection((host, port), timeout=timeout)
        conn = WSConnection(ConnectionType.CLIENT)
        target = parts.path + (f"?{parts.query}" if parts.query else "")
        request = Request(
            host=parts.netloc,
            target=target,
            extra_headers=[(k.encode(), v.encode()) for k, v in headers.items()],
            subprotocols=subprotocols,
        )
        sock.sendall(conn.send(request))
        client = cls(sock, conn, max_message_bytes)
        status, body = 0, bytearray()
        while True:
            for event in client._read_events():
                if isinstance(event, AcceptConnection):
                    client.subprotocol = event.subprotocol
                    return client
                if isinstance(event, RejectConnection):
                    status = event.status_code
                    if not event.has_body:
                        sock.close()
                        raise HandshakeRefusedError(status, b"")
                elif isinstance(event, RejectData):
                    body += event.data
                    if event.body_finished:
                        sock.close()
                        raise HandshakeRefusedError(status, bytes(body))

    def _read_events(self) -> list[object]:
        data = self.sock.recv(READ_SIZE)
        if not data:
            self.sock.close()
            raise WebSocketClosedError(1006, "connection lost")
        self.conn.receive_data(data)
        return list(self.conn.events())

    def settimeout(self, seconds: float | None) -> None:
        self.sock.settimeout(seconds)

    def send_text(self, text: str) -> None:
        self.sock.sendall(self.conn.send(TextMessage(data=text)))

    def receive(self) -> str | bytes:
        """The next complete message; raises ``WebSocketClosedError`` when the socket closes."""
        while True:
            for event in self._read_events():
                if isinstance(event, Ping):
                    self.sock.sendall(self.conn.send(event.response()))
                elif isinstance(event, CloseConnection):
                    try:
                        self.sock.sendall(self.conn.send(event.response()))
                    finally:
                        self.sock.close()
                    raise WebSocketClosedError(event.code, event.reason or "")
                elif isinstance(event, TextMessage | BytesMessage):
                    self._size += len(event.data)
                    if self._size > self.max_message_bytes:
                        self.close(1009)
                        raise WebSocketClosedError(1009, "message too big")
                    data = event.data
                    self._parts.append(bytes(data) if isinstance(data, bytearray) else data)
                    if event.message_finished:
                        parts, self._parts, self._size = self._parts, [], 0
                        if isinstance(event, TextMessage):
                            return "".join(str(p) for p in parts)
                        return b"".join(p for p in parts if isinstance(p, bytes))

    def close(self, code: int = 1000) -> None:
        try:
            self.sock.sendall(self.conn.send(CloseConnection(code=code)))
        except OSError:
            pass
        finally:
            self.sock.close()
