"""The optional bundled MQTT broker: ``amqtt`` running inside PixelHub's event loop.

Off by default. MQTT 3.1.1 over TCP only, in memory only (no persistence
plugin, nothing written to the SD card), no ``$SYS`` tree. Clients must give
the configured username and password; anonymous clients are accepted only when
the owner allows it *and* the listener is bound to localhost. The password is
the stored credential ``mqtt.broker.password`` (generated when the broker is
first turned on) and is compared in constant time.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import secrets
import time
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from pydantic import BaseModel, ConfigDict

from pixelhub.integrations.mqtt import broker_available

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from pixelhub.integrations.settings import BrokerSettings

log = logging.getLogger(__name__)

MAX_CONNECTIONS = 32
SHUTDOWN_TIMEOUT = 5.0
RATE_WINDOW = 10


class BrokerStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    installed: bool
    running: bool
    address: str | None
    clients: int
    messages_per_s: float
    messages_received: int
    last_error: str | None


def new_password() -> str:
    return secrets.token_urlsafe(18)


@dataclass(frozen=True, slots=True)
class _Credentials:
    username: str
    password: str
    allow_anonymous: bool


class _Topics(dict[str, list[tuple[Any, int]]]):
    """amqtt awaits retained delivery between topics while peers can subscribe."""

    def __iter__(self) -> Iterator[str]:
        return iter(tuple(self.keys()))


class BundledBroker:
    """Start, stop and observe the in-process broker."""

    _instances: ClassVar[dict[str, BundledBroker]] = {}
    """amqtt loads plugins by dotted path, so the plugin finds its broker by token."""

    def __init__(self, password: Callable[[], str | None]) -> None:
        self._password = password
        self._broker: Any = None
        self._settings: BrokerSettings | None = None
        self._credentials: _Credentials | None = None
        self._token = secrets.token_hex(8)
        self._clients: set[str] = set()
        self._received = 0
        self._rate: deque[tuple[int, int]] = deque(maxlen=RATE_WINDOW + 1)
        self._last_error: str | None = None

    @property
    def running(self) -> bool:
        return self._broker is not None

    async def apply(self, settings: BrokerSettings) -> None:
        """Run with ``settings`` (restarting if they or the password changed), or stop."""
        password = self._password() or ""
        credentials = _Credentials(settings.username, password, settings.allow_anonymous)
        if (
            settings.enabled
            and self.running
            and settings == self._settings
            and credentials == self._credentials
        ):
            return
        await self.stop()
        self._settings = settings
        if not settings.enabled:
            self._last_error = None
            return
        if not broker_available():
            self._last_error = "amqtt is not installed (pip install 'pixelhub[broker]')"
            return
        if not password:
            self._last_error = "no broker password is stored"
            return
        self._credentials = credentials
        await self._start(settings)

    async def _start(self, settings: BrokerSettings) -> None:
        from amqtt.broker import Broker  # noqa: PLC0415 - optional dependency, imported lazily

        class TcpBroker(Broker):  # type: ignore[misc]
            """Own every accepted TCP stream, including clients yet to send CONNECT."""

            closing = False

            async def stream_connected(
                self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, listener_name: str
            ) -> None:
                # amqtt tracks MQTT sessions only after the handshake. A peer that
                # leaves earlier can otherwise outlive the broker and its event loop.
                streams.add(writer)
                try:
                    if not self.closing:
                        await super().stream_connected(reader, writer, listener_name)
                finally:
                    writer.close()
                    try:
                        with contextlib.suppress(ConnectionError):
                            await writer.wait_closed()
                    finally:
                        streams.discard(writer)

            async def close_streams(self) -> None:
                self.closing = True
                for writer in tuple(streams):
                    writer.close()
                if streams:
                    await asyncio.gather(
                        *(writer.wait_closed() for writer in streams), return_exceptions=True
                    )

        streams: set[asyncio.StreamWriter] = set()
        logging.getLogger("amqtt").setLevel(logging.WARNING)
        host = f"[{settings.host}]" if ":" in settings.host else settings.host
        config = {
            "listeners": {
                "default": {
                    "type": "tcp",
                    "bind": f"{host}:{settings.port}",
                    "max_connections": MAX_CONNECTIONS,
                }
            },
            "plugins": {f"{__name__}.PixelHubBrokerPlugin": {"token": self._token}},
        }
        BundledBroker._instances[self._token] = self
        broker = TcpBroker(config, loop=asyncio.get_running_loop())
        broker._subscriptions = _Topics(broker._subscriptions)
        try:
            await broker.start()
        except Exception as exc:  # noqa: BLE001 - shown in the UI; the service keeps running
            BundledBroker._instances.pop(self._token, None)
            cause = exc.__cause__ or exc
            self._last_error = f"could not start: {cause}"[:200]
            log.warning("bundled MQTT broker: %s", self._last_error)
            return
        self._broker = broker
        self._last_error = None
        log.info("bundled MQTT broker listening on %s:%d", settings.host, settings.port)

    async def stop(self) -> None:
        broker, self._broker = self._broker, None
        if broker is not None:
            _stop_listening(broker)
            try:
                async with asyncio.timeout(SHUTDOWN_TIMEOUT):
                    await broker.close_streams()
                    await broker.shutdown()
            except Exception:
                log.exception("bundled MQTT broker did not shut down cleanly")
        BundledBroker._instances.pop(self._token, None)
        self._clients.clear()

    def status(self) -> BrokerStatus:
        settings = self._settings
        return BrokerStatus(
            installed=broker_available(),
            running=self.running,
            address=f"{settings.host}:{settings.port}" if settings and self.running else None,
            clients=len(self._clients),
            messages_per_s=self._messages_per_s(),
            messages_received=self._received,
            last_error=self._last_error,
        )

    # -- called by the plugin ------------------------------------------------------------

    def _authenticate(self, username: str | None, password: str | None) -> bool:
        credentials = self._credentials
        if credentials is None:
            return False
        if not username and not password:
            return credentials.allow_anonymous
        user_ok = hmac.compare_digest((username or "").encode(), credentials.username.encode())
        pass_ok = hmac.compare_digest((password or "").encode(), credentials.password.encode())
        return user_ok and pass_ok

    def _message(self) -> None:
        self._received += 1
        second = int(time.monotonic())
        if self._rate and self._rate[-1][0] == second:
            self._rate[-1] = (second, self._rate[-1][1] + 1)
        else:
            self._rate.append((second, 1))

    def _messages_per_s(self) -> float:
        now = int(time.monotonic())
        total = sum(count for second, count in self._rate if now - RATE_WINDOW <= second < now)
        return round(total / RATE_WINDOW, 1)


def _stop_listening(broker: Any) -> None:  # noqa: ANN401 - amqtt is untyped
    """Stop accepting clients before draining streams and awaiting amqtt shutdown."""
    for server in getattr(broker, "_servers", {}).values():
        instance = getattr(server, "instance", None)
        if instance is None:
            continue
        instance.close()


def _plugin_base() -> type[Any]:
    from amqtt.plugins.base import BaseAuthPlugin  # noqa: PLC0415

    base: type[Any] = BaseAuthPlugin
    return base


def __getattr__(name: str) -> Any:  # noqa: ANN401 - module attribute hook for amqtt's loader
    """``PixelHubBrokerPlugin`` is built on first access, so importing this module never
    imports amqtt (it is optional)."""
    if name != "PixelHubBrokerPlugin":
        raise AttributeError(name)
    plugin = _build_plugin(_plugin_base())
    globals()[name] = plugin
    return plugin


def _build_plugin(base: type[Any]) -> type[Any]:
    @dataclass
    class Config:
        token: str = ""

    class PixelHubBrokerPlugin(base):  # type: ignore[misc]
        """Authenticates against PixelHub's stored credentials and counts traffic."""

        def _owner(self) -> BundledBroker | None:
            return BundledBroker._instances.get(self.config.token)

        async def authenticate(self, *, session: Any) -> bool:  # noqa: ANN401
            owner = self._owner()
            return owner is not None and owner._authenticate(session.username, session.password)

        async def on_broker_client_connected(self, **kwargs: Any) -> None:  # noqa: ANN401
            if (owner := self._owner()) is not None:
                owner._clients.add(str(kwargs.get("client_id")))

        async def on_broker_client_disconnected(self, **kwargs: Any) -> None:  # noqa: ANN401
            if (owner := self._owner()) is not None:
                owner._clients.discard(str(kwargs.get("client_id")))

        async def on_broker_message_received(self, **_kwargs: Any) -> None:  # noqa: ANN401
            if (owner := self._owner()) is not None:
                owner._message()

    PixelHubBrokerPlugin.Config = Config
    return PixelHubBrokerPlugin
