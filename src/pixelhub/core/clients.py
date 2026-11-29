"""The display clients (emulators, kiosks, previews) currently connected."""

from __future__ import annotations

import itertools
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

ClientKind = Literal["main", "preview", "monitor"]


class DisplayClient(BaseModel):
    id: int
    kind: ClientKind
    """``main`` follows the scheduler; ``preview`` shows one app (``?app=``); ``monitor`` is
    a preview inside the management UI (``?monitor=1``), not a display in its own right."""
    app: str | None
    """The previewed app, for previews."""
    address: str
    user_agent: str
    connected_at: datetime


class DisplayClients:
    def __init__(self) -> None:
        self._clients: dict[int, DisplayClient] = {}
        self._ids = itertools.count(1)

    def connect(
        self, *, kind: ClientKind, app: str | None, address: str, user_agent: str, at: datetime
    ) -> DisplayClient:
        client = DisplayClient(
            id=next(self._ids),
            kind=kind,
            app=app,
            address=address,
            user_agent=user_agent[:200],
            connected_at=at,
        )
        self._clients[client.id] = client
        return client

    def disconnect(self, client: DisplayClient) -> None:
        self._clients.pop(client.id, None)

    def all(self) -> list[DisplayClient]:
        return list(self._clients.values())
