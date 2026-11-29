"""The HTTPS listener: a second uvicorn server in the same event loop, sharing the app.

The HTTP server owns the application's lifespan and the process's signals; this one
serves the same ASGI app over TLS without either (``lifespan="off"``, no signal
capture), so it can be started, moved to another port, given a renewed certificate
or stopped while PixelHub runs. A socket for a port below 1024 can be opened before
PixelHub drops root (``prebind``); later changes to such a port need a restart.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
from typing import TYPE_CHECKING, Any

import uvicorn

from pixelhub.engine.tasks import cancel_and_wait, spawn

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

log = logging.getLogger(__name__)

STOP_TIMEOUT = 10.0


class _QuietServer(uvicorn.Server):
    """Leaves SIGINT/SIGTERM to the HTTP server, which stops the whole process."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


def bind(host: str, port: int) -> socket.socket:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host.strip("[]"), port))
    except OSError:
        sock.close()
        raise
    sock.set_inheritable(True)
    return sock


class TlsListener:
    """Implements ``pixelhub.core.https.Listener`` with uvicorn."""

    def __init__(self, app: Any, host: str, options: dict[str, Any]) -> None:  # noqa: ANN401 - ASGI app
        self._app = app
        self._host = host
        self._options = options
        self._server: _QuietServer | None = None
        self._task: asyncio.Task[None] | None = None
        self._port: int | None = None
        self._prebound: dict[int, socket.socket] = {}

    @property
    def port(self) -> int | None:
        """The port being served, or None."""
        return self._port if self._task is not None and not self._task.done() else None

    def prebind(self, port: int) -> None:
        """Open the socket now (as root, before privileges are dropped)."""
        self._prebound[port] = bind(self._host, port)

    async def serve(self, port: int, certfile: Path, keyfile: Path) -> None:
        await self.close()
        sock = self._prebound.pop(port, None) or bind(self._host, port)
        config = uvicorn.Config(
            self._app,
            ssl_certfile=str(certfile),
            ssl_keyfile=str(keyfile),
            lifespan="off",
            **self._options,
        )
        try:
            config.load()  # fails here, not in the task, for a bad certificate
        except Exception:
            sock.close()
            raise
        server = _QuietServer(config)
        self._server, self._port = server, port
        self._task = spawn(server.serve(sockets=[sock]), name="pixelhub-https")
        log.info("serving HTTPS on %s:%d", self._host, port)

    async def reload(self, certfile: Path, keyfile: Path) -> None:
        server = self._server
        if server is None or server.config.ssl is None:
            return
        server.config.ssl.load_cert_chain(str(certfile), str(keyfile))
        log.info("HTTPS certificate reloaded")

    async def close(self) -> None:
        server, task = self._server, self._task
        self._server = self._task = None
        self._port = None
        if server is None or task is None:
            return
        server.should_exit = True
        try:
            async with asyncio.timeout(STOP_TIMEOUT):
                await asyncio.shield(task)
        except TimeoutError:
            await cancel_and_wait(task)
        log.info("HTTPS listener stopped")

    def close_prebound(self) -> None:
        for sock in self._prebound.values():
            sock.close()
        self._prebound.clear()
