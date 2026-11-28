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

PASSWORD = "correct horse battery"


def hub_of(client: TestClient) -> Hub:
    hub: Hub = client.app.state.hub  # type: ignore[attr-defined]
    return hub


def complete_setup(client: TestClient, password: str = PASSWORD) -> None:
    code = hub_of(client).auth.setup_code
    assert code is not None
    response = client.post("/api/setup", json={"code": code, "password": password})
    assert response.status_code == 200, response.text


@contextmanager
def running(boot: BootConfig, *, logged_in: bool = True, **kwargs: Any) -> Iterator[TestClient]:
    """A started app and client; logged in (after first-run setup) unless told otherwise."""
    with TestClient(create_app(boot, **kwargs)) as client:
        if logged_in:
            complete_setup(client)
        yield client


def wait_for(condition: Callable[[], bool], timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition not met in time"
        time.sleep(0.005)
