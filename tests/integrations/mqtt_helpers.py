"""A real in-process broker (the bundled amqtt one) and polling helpers for MQTT tests."""

from __future__ import annotations

import asyncio
import socket
from collections.abc import Callable
from datetime import UTC, datetime

from pixelhub.integrations.mqtt.broker import BundledBroker
from pixelhub.integrations.mqtt.client import Endpoint
from pixelhub.integrations.settings import BrokerSettings

PASSWORD = "broker-secret"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


def now() -> datetime:
    return datetime.now(UTC)


async def start_broker(port: int, **settings: object) -> BundledBroker:
    broker = BundledBroker(lambda: PASSWORD)
    await broker.apply(BrokerSettings(enabled=True, port=port, **settings))
    assert broker.running, broker.status().last_error
    return broker


def endpoint(port: int, **overrides: object) -> Endpoint:
    values: dict[str, object] = {
        "host": "127.0.0.1",
        "port": port,
        "client_id": "pixelhub-test",
        "username": "pixelhub",
        "password": PASSWORD,
        "keepalive_s": 10,
    }
    values.update(overrides)
    return Endpoint(**values)  # type: ignore[arg-type]


async def eventually(condition: Callable[[], bool], timeout: float = 5.0) -> None:  # noqa: ASYNC109
    """Wait in real time (threads and sockets are involved) until ``condition()``."""
    async with asyncio.timeout(timeout):
        while not condition():  # noqa: ASYNC110 - polling a condition set by another thread
            await asyncio.sleep(0.02)
