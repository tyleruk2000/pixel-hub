"""Getting messages to the server without ever slowing the sim down.

The poll thread ``offer``s messages; nothing it does can block on the network.
The mailbox keeps only the newest message per (sim, kind) plus a short queue of
events (bounded, oldest dropped), so a slow link or a server restart costs
dropped samples, never memory. The sender connects by WebSocket with the token
in the ``Authorization`` header and reconnects with jittered backoff; if the
WebSocket cannot be used (a proxy that refuses upgrades) it posts batches over
HTTP instead.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
import time
import urllib.error
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Literal

from pixelhub_bridge import __version__
from pixelhub_bridge.protocol import encode

log = logging.getLogger(__name__)

STREAM_PATH = "/api/bridge/v1/stream"
BATCH_PATH = "/api/bridge/v1/messages"
INFO_PATH = "/api/bridge/v1/info"
MAX_EVENTS = 32
MAX_AGE_S = 5.0
"""Latest values older than this when the link comes back are not sent."""
BACKOFF_BASE_S = 1.0
BACKOFF_MAX_S = 30.0
AUTH_BACKOFF_S = 60.0
HTTP_INTERVAL_S = 0.25
HTTP_BATCH = 32
WS_FAILURES_BEFORE_HTTP = 3
USER_AGENT = f"PixelHubSimBridge/{__version__}"
Mode = Literal["auto", "websocket", "http"]
ORDER = ("status", "session", "telemetry", "standings")


class AuthRejectedError(Exception):
    """The server does not know the token (revoked or mistyped)."""


@dataclass
class Mailbox:
    """Latest-wins storage between the poll thread and the sender."""

    latest: dict[tuple[str, str], tuple[float, dict[str, Any]]] = field(default_factory=dict)
    events: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=MAX_EVENTS))
    superseded: int = 0

    def put(self, message: dict[str, Any], now: float) -> None:
        if message["kind"] == "event":
            self.events.append(message)
            return
        key = (message["sim"], message["kind"])
        if key in self.latest:
            self.superseded += 1
        self.latest[key] = (now, message)

    def take(self, now: float, limit: int = 64) -> list[dict[str, Any]]:
        """Pending messages in a sensible order (status first, events last), at most ``limit``."""
        out: list[dict[str, Any]] = []
        for kind in ORDER:
            for key in [k for k in self.latest if k[1] == kind]:
                at, message = self.latest.pop(key)
                if now - at <= MAX_AGE_S or kind in ("status", "session"):
                    out.append(message)
        while self.events and len(out) < limit:
            out.append(self.events.popleft())
        return out[:limit]

    def __len__(self) -> int:
        return len(self.latest) + len(self.events)


@dataclass
class LinkStatus:
    state: str = "starting"
    detail: str = ""
    sent: int = 0
    failures: int = 0
    mode: str = "websocket"


class Transport:
    def __init__(
        self,
        server_url: str,
        token: str,
        *,
        mode: Mode = "auto",
        clock: Any = time.monotonic,  # noqa: ANN401 - a callable returning seconds
        rng: Any = random.random,  # noqa: ANN401
    ) -> None:
        self.server_url = server_url.rstrip("/")
        self.token = token
        self.mode: Mode = mode
        self.mailbox = Mailbox()
        self.status = LinkStatus()
        self._clock = clock
        self._rng = rng
        self._wake = asyncio.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stopping = False

    # -- from any thread -------------------------------------------------------------------

    def offer(self, message: dict[str, Any]) -> None:
        """Hand over a message; returns at once (safe from the poll thread)."""
        loop = self._loop
        if loop is None:
            self._put(message)
        else:
            with contextlib.suppress(RuntimeError):  # loop closing
                loop.call_soon_threadsafe(self._put, message)

    def _put(self, message: dict[str, Any]) -> None:
        self.mailbox.put(message, self._clock())
        self._wake.set()

    # -- the sender ----------------------------------------------------------------------

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        ws_failures = 0
        attempt = 0
        while not self._stopping:
            use_http = self.mode == "http" or (
                self.mode == "auto" and ws_failures >= WS_FAILURES_BEFORE_HTTP
            )
            try:
                if use_http:
                    self.status.mode = "http"
                    await self._run_http()
                else:
                    self.status.mode = "websocket"
                    await self._run_websocket()
                attempt = 0
            except AuthRejectedError:
                self.status.state, self.status.detail = "unauthorized", "token rejected"
                log.error(  # noqa: TRY400 - no traceback wanted
                    "the server rejected the bridge token; run `pixelhub-sim-bridge setup`"
                )
                await self._sleep(AUTH_BACKOFF_S)
                continue
            except (OSError, TimeoutError, ConnectionError, _WsUnusableError) as exc:
                self.status.failures += 1
                if not use_http:
                    ws_failures += 1
                self.status.state, self.status.detail = "disconnected", str(exc)[:120]
                log.info("link down (%s); retrying", exc)
            attempt += 1
            await self._sleep(self._backoff(attempt))

    def stop(self) -> None:
        self._stopping = True
        self._wake.set()

    def _backoff(self, attempt: int) -> float:
        delay = min(BACKOFF_BASE_S * 2 ** max(0, attempt - 1), BACKOFF_MAX_S)
        return float(delay * (0.5 + self._rng() / 2))

    async def _sleep(self, seconds: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stop_wait(), timeout=seconds)

    async def _stop_wait(self) -> None:
        while not self._stopping:
            self._wake.clear()
            await self._wake.wait()

    async def _run_websocket(self) -> None:
        from websockets.asyncio.client import connect  # noqa: PLC0415 - optional at import
        from websockets.exceptions import ConnectionClosed, InvalidStatus  # noqa: PLC0415

        url = _ws_url(self.server_url) + STREAM_PATH
        headers = {"Authorization": f"Bearer {self.token}", "User-Agent": USER_AGENT}
        try:
            async with connect(
                url,
                additional_headers=headers,
                open_timeout=10,
                max_size=2**20,
                ping_interval=20,
                ping_timeout=20,
                user_agent_header=USER_AGENT,
            ) as ws:
                welcome = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
                if welcome.get("type") != "welcome" or welcome.get("protocol") != 1:
                    raise _WsUnusableError("unexpected welcome from the server")
                self.status.state, self.status.detail = "connected", url
                log.info("connected to %s", url)
                while not self._stopping:
                    for message in self.mailbox.take(self._clock()):
                        await ws.send(encode(message))
                        self.status.sent += 1
                    if not len(self.mailbox):
                        self._wake.clear()
                        receive = asyncio.ensure_future(ws.recv())
                        wake = asyncio.ensure_future(self._wake.wait())
                        done, _ = await asyncio.wait(
                            {receive, wake}, return_when=asyncio.FIRST_COMPLETED
                        )
                        wake.cancel()
                        if receive in done:
                            receive.result()  # the server sends nothing else; raises on close
                        else:
                            receive.cancel()
        except InvalidStatus as exc:
            code = exc.response.status_code
            if code == 401:
                raise AuthRejectedError from exc
            raise _WsUnusableError(f"server answered {code} to the WebSocket upgrade") from exc
        except ConnectionClosed as exc:
            if exc.rcvd is not None and exc.rcvd.code == 4001:
                raise AuthRejectedError from exc
            raise ConnectionError(f"connection closed ({exc})") from exc

    async def _run_http(self) -> None:
        url = self.server_url + BATCH_PATH
        self.status.state, self.status.detail = "connected", url + " (HTTP)"
        while not self._stopping:
            batch = self.mailbox.take(self._clock(), HTTP_BATCH)
            if batch:
                await asyncio.to_thread(self._post, url, batch)
                self.status.sent += len(batch)
            await asyncio.sleep(HTTP_INTERVAL_S)

    def _post(self, url: str, batch: list[dict[str, Any]]) -> None:
        body = json.dumps({"messages": batch}, separators=(",", ":")).encode()
        request = urllib.request.Request(  # noqa: S310 - the owner's own server URL
            url,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
                response.read(4096)
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise AuthRejectedError from exc
            raise ConnectionError(f"server answered {exc.code}") from exc


class _WsUnusableError(Exception):
    pass


def _ws_url(server_url: str) -> str:
    if server_url.startswith("https://"):
        return "wss://" + server_url.removeprefix("https://")
    return "ws://" + server_url.removeprefix("http://")


def server_info(server_url: str, timeout: float = 5.0) -> dict[str, Any]:
    """``GET /api/bridge/v1/info``: is this a PixelHub that accepts bridges?"""
    request = urllib.request.Request(  # noqa: S310
        server_url.rstrip("/") + INFO_PATH, headers={"User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        info: dict[str, Any] = json.loads(response.read(65536))
    if info.get("server") != "pixelhub":
        raise ValueError("that address is not a PixelHub server")
    return info
