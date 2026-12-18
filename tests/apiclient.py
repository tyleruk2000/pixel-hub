"""Helpers for API tests: building a client and getting past first-run setup."""

from __future__ import annotations

import time
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from fastapi.testclient import TestClient

from pixelhub.api import create_app

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from pixelhub.config import BootConfig
    from pixelhub.core.hub import Hub


def hub_of(client: TestClient) -> Hub:
    hub: Hub = client.app.state.hub  # type: ignore[attr-defined]
    return hub


def complete_setup(client: TestClient) -> None:
    response = client.post("/api/session", json={})
    assert response.status_code == 200, response.text
    if response.json()["setup_required"]:
        response = client.post("/api/setup", json={})
        assert response.status_code == 200, response.text


@contextmanager
def running(boot: BootConfig, *, logged_in: bool = True, **kwargs: Any) -> Iterator[TestClient]:
    """A started client with a management cookie by default."""
    with TestClient(create_app(boot, **kwargs)) as client:
        if logged_in:
            complete_setup(client)
        yield client


def wait_for(condition: Callable[[], bool], timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition not met in time"
        time.sleep(0.005)
