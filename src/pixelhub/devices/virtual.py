"""A virtual network display: the reference client of the device protocol.

``VirtualDevice`` speaks docs/display-protocol.md exactly as firmware must:
it registers and shows its pairing code, polls for approval, keeps its token
in a file (mode 0600), pulls frames with ``If-None-Match`` or streams them
over the push WebSocket (chunks, regions, every format and compression),
posts status and input, and backs off as §5.4 and §6.9 say. The test suite
runs it against the real ASGI app; ``pixelhub virtual-device`` runs it
against a server on the network.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import random
import time
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol

from pixelhub.devices.assembler import Ack, FrameAssembler
from pixelhub.devices.encode import (
    FrameError,
    decode_pixels,
    decompress,
    payload_length,
)
from pixelhub.devices.protocol import BASE_PATH, SUBPROTOCOL

if TYPE_CHECKING:
    from collections.abc import Callable

    import httpx
    from PIL import Image

    from pixelhub.devices.capabilities import Compression, DisplayCapabilities, PixelFormat

log = logging.getLogger(__name__)

UNPAIRING_CODES = frozenset({"token_revoked", "token_unknown"})
MAX_BACKOFF_EXPONENT = 6


class UnpairedError(Exception):
    """The server revoked or does not know the token: it was erased (§3.5)."""


class PairingFailedError(Exception):
    pass


class ServerChangedError(Exception):
    """``GET info`` reports another server than the one paired with: the token stays put
    and is not sent (§11)."""


REQUIRED_FRAME_HEADERS = (
    "X-PixelHub-Format",
    "X-PixelHub-Width",
    "X-PixelHub-Height",
    "X-PixelHub-Stride",
    "X-PixelHub-Compression",
    "X-PixelHub-Uncompressed-Length",
    "X-PixelHub-CRC32",
    "X-PixelHub-Frame-Id",
    "Content-Length",
)
"""§5.1: a 200 frame without any of these is refused (the image is kept)."""
SHORT_RETRY_S = 10
"""§5.1: a 429 asking for at most this long is waited out within the wake (once)."""
MAX_REMEMBERED_COMMANDS = 16


class Transport(Protocol):
    """A WebSocket as the push client needs it."""

    def send_text(self, text: str) -> None: ...

    def receive(self) -> str | bytes:
        """The next message; raises when the socket is closed."""
        ...

    def close(self, code: int = 1000) -> None: ...


@dataclass
class Pairing:
    """A device's saved pairing (NVS on real firmware)."""

    server: str
    token: str
    server_id: str
    device_key: str
    name: str


@dataclass(frozen=True, slots=True)
class PullResult:
    status: int
    frame_id: int | None
    next_poll: int
    refresh: Literal["full", "partial"] | None
    config_changed: bool


def reconnect_delay(attempt: int, rng: random.Random) -> float:
    """§6.9: ``min(60 s, 2^n s) * U(0.5, 1.0)``."""
    return min(60.0, 2.0**attempt) * rng.uniform(0.5, 1.0)


def failed_wake_sleep(failures: int, poll_interval_s: int) -> float:
    """§5.4: after a failed wake, sleep ``min(poll_interval_s, 60 s * 2^k)`` (k capped at 6)."""
    return float(min(poll_interval_s, 60 * 2 ** min(failures, MAX_BACKOFF_EXPONENT)))


@dataclass
class VirtualDevice:
    http: httpx.Client
    capabilities: DisplayCapabilities
    state_file: Path | None = None
    sleep: Callable[[float], None] = time.sleep
    rng: random.Random = field(default_factory=random.Random)
    pairing: Pairing | None = None
    config: dict[str, Any] | None = None
    etag: str | None = None
    frame_id: int | None = None
    commands_done: list[dict[str, str]] = field(default_factory=list)
    executed: list[str] = field(default_factory=list)
    """Ids of commands already run (RTC memory on firmware): never run twice (§10.1)."""
    pending_input: list[dict[str, Any]] = field(default_factory=list)
    """Presses made since the last wake; posted before ``GET frame`` (§5.4)."""
    framebuffer: Image.Image | None = None
    uptime_start: float = field(default_factory=time.monotonic)
    log: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.pairing is None and self.state_file is not None and self.state_file.is_file():
            self.pairing = Pairing(**json.loads(self.state_file.read_text()))

    # -- helpers -----------------------------------------------------------------------

    def _note(self, message: str) -> None:
        self.log.append(message)
        log.info("virtual device: %s", message)

    def _headers(self) -> dict[str, str]:
        if self.pairing is None:
            raise UnpairedError("not paired")
        return {"Authorization": f"Bearer {self.pairing.token}"}

    def _check(self, response: httpx.Response) -> httpx.Response:
        """Act on errors: a 401 with an unpairing code erases the token."""
        if response.status_code == 401:  # noqa: PLR2004
            code = _code(response)
            if code in UNPAIRING_CODES:
                self.forget()
                raise UnpairedError(code)
        return response

    def _save(self) -> None:
        if self.state_file is None or self.pairing is None:
            return
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(asdict(self.pairing), fh)
        tmp.replace(self.state_file)

    def forget(self) -> None:
        """Erase the token (factory reset, or the server said it is revoked)."""
        self.pairing = None
        self.config = None
        if self.state_file is not None:
            self.state_file.unlink(missing_ok=True)

    @property
    def caps_document(self) -> dict[str, Any]:
        return self.capabilities.model_dump(mode="json")

    # -- pairing (§3) ------------------------------------------------------------------

    def info(self) -> dict[str, Any]:
        response = self.http.get(f"{BASE_PATH}/info")
        response.raise_for_status()
        info: dict[str, Any] = response.json()
        return info

    def register(self) -> dict[str, Any]:
        response = self.http.post(
            f"{BASE_PATH}/register", json={"capabilities": self.caps_document}
        )
        if response.status_code != 201:  # noqa: PLR2004
            raise PairingFailedError(f"register: HTTP {response.status_code} {_code(response)}")
        registration: dict[str, Any] = response.json()
        self._note(f"pairing code {registration['code']}")
        return registration

    def poll_pairing(self, registration: dict[str, Any]) -> bool:
        """One poll; True once approved and the token is stored."""
        response = self.http.get(
            f"{BASE_PATH}/pairing/{registration['pairing_id']}",
            headers={"Authorization": f"Bearer {registration['poll_secret']}"},
        )
        if response.status_code == 429:  # noqa: PLR2004
            return False
        if response.status_code != 200:  # noqa: PLR2004
            raise PairingFailedError(f"pairing: HTTP {response.status_code} {_code(response)}")
        body = response.json()
        if body["status"] != "approved":
            registration["_expires_in_s"] = int(body.get("expires_in_s", 0))
            return False
        self.pairing = Pairing(
            str(self.http.base_url).rstrip("/"),
            body["token"],
            body["server_id"],
            body["device_key"],
            body["name"],
        )
        self._save()
        self._note(f"paired as {body['name']}")
        return True

    def pair(self, on_code: Callable[[str], None], timeout_s: float = 600) -> None:
        """Register and poll until approved. The deadline comes from ``expires_in_s`` of the
        registration; later answers may only bring it forward (§3.4)."""
        registration = self.register()
        on_code(registration["code"])
        started = time.monotonic()
        deadline = started + min(timeout_s, float(registration["expires_in_s"]))
        interval = float(registration["poll_interval_s"])
        while not self.poll_pairing(registration):
            left = registration.get("_expires_in_s")
            if isinstance(left, int):
                deadline = min(deadline, time.monotonic() + left)
            if time.monotonic() > deadline:
                raise PairingFailedError("not approved in time")
            self.sleep(interval * self.rng.uniform(0.8, 1.2))

    # -- pull (§5) ---------------------------------------------------------------------

    def announce_capabilities(self) -> None:
        """Report the current hardware once per boot, after checking server identity."""
        self.check_server()
        response = self._check(
            self.http.post(
                f"{BASE_PATH}/capabilities",
                headers=self._headers(),
                json={"capabilities": self.caps_document},
            )
        )
        if response.status_code not in (404, 405):  # old v1 servers lack this extension
            response.raise_for_status()

    def fetch_config(self) -> dict[str, Any]:
        headers = self._headers()
        if self.config is not None:
            headers["If-None-Match"] = f'"c{self.config["config_version"]}"'
        response = self._check(self.http.get(f"{BASE_PATH}/config", headers=headers))
        if response.status_code == 304 and self.config is not None:  # noqa: PLR2004
            return self.config
        response.raise_for_status()
        self.config = response.json()
        return self.config

    def check_server(self) -> None:
        """§11: before the first token-bearing request of a wake, confirm the server."""
        if self.pairing is not None and self.info()["server_id"] != self.pairing.server_id:
            raise ServerChangedError("the server at this address is not the one paired with")

    def pull(self) -> PullResult:
        """``GET frame``: decode and verify a new frame into the framebuffer."""
        headers = self._headers()
        if self.etag is not None:
            headers["If-None-Match"] = self.etag
        response = self._check(self.http.get(f"{BASE_PATH}/frame", headers=headers))
        for attempt in range(2):
            if response.status_code != 429:  # noqa: PLR2004
                break
            # Rate limited (§5.1): not a failed wake. A short wait once, else sleep it out.
            wait = _next_poll(response.headers.get("Retry-After"), self.capabilities, self.config)
            if attempt or wait > SHORT_RETRY_S:
                return PullResult(429, self.frame_id, wait, None, config_changed=False)
            self.sleep(wait)
            response = self._check(self.http.get(f"{BASE_PATH}/frame", headers=headers))
        changed = self.config is None or response.headers.get("X-PixelHub-Config-Version") != str(
            self.config.get("config_version")
        )
        next_poll = _next_poll(
            response.headers.get("X-PixelHub-Next-Poll"), self.capabilities, self.config
        )
        if response.status_code == 304:  # noqa: PLR2004
            return PullResult(304, self.frame_id, next_poll, None, changed)
        response.raise_for_status()
        h = response.headers
        missing = [name for name in REQUIRED_FRAME_HEADERS if name not in h]
        if missing:
            raise FrameError(f"frame without {', '.join(missing)}")
        fmt: PixelFormat = h["X-PixelHub-Format"]  # type: ignore[assignment]
        compression: Compression = h["X-PixelHub-Compression"]  # type: ignore[assignment]
        width, height = int(h["X-PixelHub-Width"]), int(h["X-PixelHub-Height"])
        if (width, height) != self.capabilities.native_size:
            raise FrameError("frame size differs from the native size")
        expected = payload_length(fmt, width, height)
        window = int((self.config or {}).get("deflate_window_bits", 15))
        payload = decompress(response.content, fmt, compression, expected, window)
        if len(payload) != expected or f"{zlib.crc32(payload):08x}" != h["X-PixelHub-CRC32"]:
            raise FrameError("length or CRC mismatch")
        self.framebuffer = decode_pixels(payload, fmt, width, height)
        self.etag = h.get("ETag")  # optional: without it, no If-None-Match next time
        self.frame_id = int(h["X-PixelHub-Frame-Id"])
        refresh: Literal["full", "partial"] = (
            "full" if h.get("X-PixelHub-Refresh") == "full" else "partial"
        )
        return PullResult(200, self.frame_id, next_poll, refresh, changed)

    def status_document(self, wake_reason: str = "timer") -> dict[str, Any]:
        done, self.commands_done = self.commands_done[:8], self.commands_done[8:]
        return {
            "frame_id_shown": self.frame_id,
            "etag_shown": self.etag,
            "firmware_version": self.capabilities.firmware_version,
            "uptime_s": int(time.monotonic() - self.uptime_start),
            "wake_reason": wake_reason,
            # A desktop reference client has no board telemetry.
            "rssi_dbm": None,
            "battery_mv": None,
            "battery_pct": None,
            "free_heap_bytes": None,
            "commands_done": done,
        }

    def post_status(self, wake_reason: str = "timer") -> None:
        response = self._check(
            self.http.post(
                f"{BASE_PATH}/status",
                json=self.status_document(wake_reason),
                headers=self._headers(),
            )
        )
        response.raise_for_status()

    def send_input(self, events: list[dict[str, Any]]) -> int:
        response = self._check(
            self.http.post(f"{BASE_PATH}/input", json={"events": events}, headers=self._headers())
        )
        return response.status_code

    def unpair(self) -> None:
        """Factory reset: tell the server, then erase the token whatever it said."""
        with contextlib.suppress(Exception):
            self.http.post(f"{BASE_PATH}/unpair", json={}, headers=self._headers())
        self.forget()

    def _run_commands(self) -> None:
        for command in (self.config or {}).get("commands", []):
            if command["id"] in self.executed:
                continue  # still listed until the server saw the result: never run twice
            self.executed = [*self.executed, command["id"]][-MAX_REMEMBERED_COMMANDS:]
            known = command["command"] in (
                "set_brightness",
                "identify",
                "refetch_config",
                "restart",
            )
            self.commands_done.append(
                {"id": command["id"], "result": "ok" if known else "unsupported"}
            )
            self._note(f"command {command['command']}")

    def wake(self) -> PullResult:
        """One wake cycle (§5.4): server check, config if needed, commands, pending input,
        frame, status."""
        self.check_server()
        if self.config is None:
            self.fetch_config()
            self._run_commands()
        if self.pending_input:
            events, self.pending_input = self.pending_input[-32:], []
            self.send_input(events)
        result = self.pull()
        if result.config_changed:
            self.fetch_config()
            self._run_commands()
        self.post_status()
        return result

    def run_pull(self, cycles: int | None, on_frame: Callable[[PullResult], None]) -> None:
        """Wake, sleep for Next-Poll, repeat; failed wakes back off (§5.4)."""
        failures = 0
        n = 0
        while cycles is None or n < cycles:
            n += 1
            try:
                result = self.wake()
            except (UnpairedError, ServerChangedError):
                raise
            except Exception as exc:
                if cycles is not None and n >= cycles:
                    raise ConnectionError(f"final wake failed: {exc}") from exc
                failures += 1
                interval = int((self.config or {}).get("poll_interval_s", 300))
                self._note(f"wake failed ({exc}); sleeping")
                self.sleep(failed_wake_sleep(failures - 1, interval))
                continue
            failures = 0
            on_frame(result)
            if cycles is None or n < cycles:
                self.sleep(result.next_poll)

    # -- push (§6) ---------------------------------------------------------------------

    def push(
        self,
        transport: Transport,
        *,
        frames: int | None,
        window: int = 1,
        max_message_bytes: int | None = None,
        on_frame: Callable[[int], None] | None = None,
    ) -> PushSession:
        """Run a push session until ``frames`` frames were shown (or the socket closes)."""
        session = PushSession(self, transport)
        session.hello(window=window, max_message_bytes=max_message_bytes)
        shown = 0
        while frames is None or shown < frames:
            ack = session.next_frame()
            session.ack(ack)
            if ack.result == "shown":
                if shown == 0:
                    self.send_ws_status(transport)  # status follows the first frame (§6.3)
                shown += 1
                if on_frame is not None:
                    on_frame(ack.frame_id)
        return session

    def on_text(self, transport: Transport, message: dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "config":
            self.config = message["config"]
        elif kind == "command":
            known = message.get("command") in (
                "set_brightness",
                "identify",
                "refetch_config",
                "restart",
            )
            result = "ok" if known else "unsupported"
            transport.send_text(
                json.dumps({"type": "command_result", "id": message["id"], "result": result})
            )
            self._note(f"command {message.get('command')}")
        elif kind == "error":
            self._note(f"server error {message.get('code')}: {message.get('detail')}")

    def send_ws_status(self, transport: Transport) -> None:
        transport.send_text(json.dumps({"type": "status", "status": self.status_document()}))

    def save_png(self, path: Path, *, upright: bool = True) -> Path:
        """The framebuffer as PNG (turned upright for the mounting in the config)."""
        if self.framebuffer is None:
            raise FrameError("no frame yet")
        image = self.framebuffer
        orientation = int((self.config or {}).get("orientation", 0))
        if upright and orientation:
            image = image.rotate(-orientation, expand=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path)
        return path

    def push_url(self) -> str:
        base = self.pairing.server if self.pairing else str(self.http.base_url)
        return (
            base.replace("http://", "ws://", 1).replace("https://", "wss://", 1) + f"{BASE_PATH}/ws"
        )

    @staticmethod
    def subprotocols() -> list[str]:
        return [SUBPROTOCOL]


class PushSession:
    """One push connection, step by step: hello, frames, acks (tests drive the acks)."""

    def __init__(self, device: VirtualDevice, transport: Transport) -> None:
        self.device = device
        self.transport = transport
        self.assembler: FrameAssembler | None = None
        self.messages: list[bytes] = []
        """Binary messages of the frame completed last (for inspection)."""
        self.welcome: dict[str, Any] = {}

    def hello(self, *, window: int = 1, max_message_bytes: int | None = None) -> None:
        caps = self.device.capabilities
        mmb = max_message_bytes or caps.transport.max_message_bytes
        self.transport.send_text(
            json.dumps(
                {
                    "type": "hello",
                    "protocol": 1,
                    "firmware_version": caps.firmware_version,
                    "last_frame_id": self.device.frame_id,
                    "config_version": (self.device.config or {}).get("config_version"),
                    "credits": window,
                    "max_message_bytes": mmb,
                }
            )
        )
        self.welcome = json.loads(_text(self.transport.receive()))
        if self.welcome.get("type") != "welcome":
            raise FrameError("expected welcome")
        self.assembler = FrameAssembler(
            caps.native_width,
            caps.native_height,
            int(self.welcome["max_message_bytes"]),
            caps.transport.deflate_window_bits,
            formats=caps.pixel_formats,
            compressions=caps.compression,
        )
        if self.device.framebuffer is not None:
            self.assembler.framebuffer = self.device.framebuffer

    def next_frame(self) -> Ack:
        """Receive until a frame completes (shown or failed); text messages are handled."""
        assert self.assembler is not None  # noqa: S101 - hello() first
        parts: list[bytes] = []
        while True:
            message = self.transport.receive()
            if isinstance(message, str):
                self.device.on_text(self.transport, json.loads(message))
                continue
            parts.append(message)
            result = self.assembler.receive(message)
            if result is None:
                continue
            self.messages = parts
            if result.result == "shown":
                self.device.frame_id = result.frame_id
                self.device.framebuffer = self.assembler.framebuffer
            return result

    def ack(self, ack: Ack) -> None:
        self.transport.send_text(json.dumps(ack.message()))


def _text(message: str | bytes) -> str:
    if isinstance(message, bytes):
        raise FrameError("expected a text message")
    return message


def _code(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    return body.get("code") if isinstance(body, dict) else None


def _next_poll(header: str | None, caps: DisplayCapabilities, config: dict[str, Any] | None) -> int:
    """§5.3, device side: clamp to ``[max(1, min_refresh), 86400]``; default poll_interval."""
    default = int((config or {}).get("poll_interval_s", 300))
    try:
        value = int(header) if header is not None else default
    except ValueError:
        value = default
    floor = max(1, int(-(-caps.min_refresh_interval_s // 1)))
    return max(floor, min(86400, value))
