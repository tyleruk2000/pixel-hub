"""The transport against small in-process servers: latest-wins, reconnects, auth, HTTP."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.http11 import Request, Response

from pixelhub_bridge.transport import MAX_EVENTS, Mailbox, Transport

TOKEN = "phsb1_" + "b" * 32


def msg(kind: str, seq: int, sim: str = "iracing") -> dict[str, Any]:
    return {"v": 1, "sim": sim, "kind": kind, "seq": seq, "t": float(seq), "data": {}}


def test_mailbox_keeps_the_latest_and_bounds_events() -> None:
    box = Mailbox()
    for seq in range(10):
        box.put(msg("telemetry", seq), now=0.0)
    for seq in range(100):
        box.put(msg("event", seq), now=0.0)
    box.put(msg("status", 1), now=0.0)
    out = box.take(now=1.0, limit=100)
    assert [m["kind"] for m in out[:2]] == ["status", "telemetry"]
    assert out[1]["seq"] == 9 and box.superseded == 9
    assert len(out) == 2 + MAX_EVENTS and out[-1]["seq"] == 99
    box.put(msg("telemetry", 11), now=0.0)
    assert box.take(now=10.0) == []  # too old to be worth sending after an outage


async def _server(handler: Any, process: Any = None) -> tuple[Any, str]:
    server = await serve(handler, "127.0.0.1", 0, process_request=process)
    port = server.sockets[0].getsockname()[1]
    return server, f"http://127.0.0.1:{port}"


async def test_streams_with_the_token_and_reconnects() -> None:
    received: list[dict[str, Any]] = []
    auth: list[str | None] = []
    connections = 0

    async def handler(ws: ServerConnection) -> None:
        nonlocal connections
        connections += 1
        auth.append(ws.request.headers.get("Authorization") if ws.request else None)
        await ws.send(json.dumps({"type": "welcome", "protocol": 1}))
        async for text in ws:
            received.append(json.loads(text))
            if len(received) == 2 and connections == 1:
                await ws.close()  # the server restarts

    server, url = await _server(handler)
    transport = Transport(url, TOKEN, rng=lambda: 0.0)
    task = asyncio.create_task(transport.run())
    try:
        for seq in range(3):
            transport.offer(msg("event", seq))
            await asyncio.sleep(0.05)
        for _ in range(100):
            if len(received) >= 3 and connections == 2:
                break
            if connections == 2:
                transport.offer(msg("event", 3))
            await asyncio.sleep(0.05)
        assert connections == 2
        assert auth[0] == f"Bearer {TOKEN}"
        assert [m["seq"] for m in received][:2] == [0, 1]
        assert transport.status.state == "connected"
    finally:
        transport.stop()
        await asyncio.wait_for(task, 5)
        server.close()


async def test_a_rejected_token_backs_off() -> None:
    def deny(_conn: ServerConnection, _request: Request) -> Response:
        return Response(401, "Unauthorized", Headers([("Content-Length", "0")]), b"")

    async def handler(ws: ServerConnection) -> None:  # pragma: no cover - never accepted
        await ws.close()

    server, url = await _server(handler, deny)
    transport = Transport(url, TOKEN, mode="websocket", rng=lambda: 0.0)
    task = asyncio.create_task(transport.run())
    try:
        for _ in range(50):
            if transport.status.state == "unauthorized":
                break
            await asyncio.sleep(0.05)
        assert transport.status.state == "unauthorized"
    finally:
        transport.stop()
        await asyncio.wait_for(task, 5)
        server.close()


def test_http_fallback_posts_batches() -> None:
    bodies: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers["Content-Length"])
            assert self.headers["Authorization"] == f"Bearer {TOKEN}"
            bodies.append(json.loads(self.rfile.read(length)))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args: object) -> None:
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}"

    async def go() -> None:
        transport = Transport(url, TOKEN, mode="http")
        task = asyncio.create_task(transport.run())
        transport.offer(msg("telemetry", 1))
        transport.offer(msg("event", 2))
        for _ in range(40):
            if bodies:
                break
            await asyncio.sleep(0.05)
        transport.stop()
        await asyncio.wait_for(task, 5)

    try:
        asyncio.run(go())
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert [m["seq"] for m in bodies[0]["messages"]] == [1, 2]
