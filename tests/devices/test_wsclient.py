"""The virtual display can receive several protocol messages in one TCP read."""

from __future__ import annotations

import socket
from typing import Any

import pytest
from wsproto import ConnectionType, WSConnection
from wsproto.events import (
    AcceptConnection,
    BytesMessage,
    CloseConnection,
    Event,
    Ping,
    Pong,
    RejectConnection,
    RejectData,
    Request,
    TextMessage,
)

from pixelhub.devices.wsclient import HandshakeRefusedError, WebSocketClient, WebSocketClosedError


class Peer:
    """Real wsproto server on the other end of a deterministic in-memory byte stream."""

    def __init__(self, *reply: Event) -> None:
        self.server = WSConnection(ConnectionType.SERVER)
        self.reply = reply
        self.inbox: list[Event] = []
        self.packet = b""
        self.closed = False
        self.timeout: float | None = None

    def sendall(self, raw: bytes) -> None:
        self.server.receive_data(raw)
        for event in self.server.events():
            self.inbox.append(event)
            if isinstance(event, Request):
                self.send(*self.reply)

    def send(self, *events: Event) -> None:
        self.packet += b"".join(self.server.send(event) for event in events)

    def recv(self, size: int) -> bytes:
        chunk, self.packet = self.packet[:size], self.packet[size:]
        return chunk

    def close(self) -> None:
        self.closed = True

    def settimeout(self, timeout: float | None) -> None:
        self.timeout = timeout


def connect(monkeypatch: pytest.MonkeyPatch, peer: Peer, limit: int = 64) -> WebSocketClient:
    monkeypatch.setattr(socket, "create_connection", lambda *_a, **_kw: peer)
    return WebSocketClient.connect(
        "ws://localhost:8080/ws/device?view=main",
        headers={"Authorization": "Bearer test-token"},
        subprotocols=["pixelhub"],
        max_message_bytes=limit,
    )


def test_first_frame_can_arrive_with_upgrade(monkeypatch: pytest.MonkeyPatch) -> None:
    peer = Peer(AcceptConnection(subprotocol="pixelhub"), TextMessage(data="hello"))
    client = connect(monkeypatch, peer)
    assert client.subprotocol == "pixelhub"
    [request] = peer.inbox
    assert isinstance(request, Request)
    assert request.target == "/ws/device?view=main"
    assert (b"authorization", b"Bearer test-token") in request.extra_headers
    assert client.receive() == "hello"
    client.settimeout(2)
    assert peer.timeout == 2
    client.send_text("ready")
    assert isinstance(peer.inbox[-1], TextMessage)
    client.close()


def test_coalesced_frames_ping_and_shutdown(monkeypatch: pytest.MonkeyPatch) -> None:
    peer = Peer(AcceptConnection())
    client = connect(monkeypatch, peer)
    peer.send(
        TextMessage(data="config"),
        BytesMessage(data=b"first", message_finished=False),
        Ping(payload=b"ping"),
        BytesMessage(data=b"second"),
    )
    assert client.receive() == "config"
    assert client.receive() == b"firstsecond"
    assert peer.inbox[-1] == Pong(payload=b"ping")
    peer.send(CloseConnection(code=1000, reason="finished"))
    with pytest.raises(WebSocketClosedError, match="finished") as exc:
        client.receive()
    assert exc.value.code == 1000
    assert peer.closed
    client.close()  # caller's finally must not mask the close reason


def test_text_limit_is_bytes_across_fragments(monkeypatch: pytest.MonkeyPatch) -> None:
    peer = Peer(AcceptConnection())
    client = connect(monkeypatch, peer, limit=3)
    peer.send(TextMessage(data="é", message_finished=False), TextMessage(data="é"))
    with pytest.raises(WebSocketClosedError, match="message too big") as exc:
        client.receive()
    assert exc.value.code == 1009
    assert peer.closed


@pytest.mark.parametrize("body", [b"", b"unavailable", b"x" * 256])
def test_refusal_closes_socket(monkeypatch: pytest.MonkeyPatch, body: bytes) -> None:
    events: list[Event] = [RejectConnection(status_code=403, has_body=bool(body))]
    if body:
        events.append(RejectData(data=body, body_finished=True))
    peer = Peer(*events)
    with pytest.raises(HandshakeRefusedError) as exc:
        connect(monkeypatch, peer)
    assert (exc.value.status, exc.value.body) == (403, body[:64])
    assert peer.closed


def test_lost_connection_and_failed_upgrade(monkeypatch: pytest.MonkeyPatch) -> None:
    peer = Peer(AcceptConnection())
    client = connect(monkeypatch, peer)
    with pytest.raises(WebSocketClosedError, match="connection lost"):
        client.receive()
    assert peer.closed
    stalled = Peer()

    def timeout(*_args: Any) -> bytes:
        raise TimeoutError

    monkeypatch.setattr(stalled, "recv", timeout)
    with pytest.raises(TimeoutError):
        connect(monkeypatch, stalled)
    assert stalled.closed
