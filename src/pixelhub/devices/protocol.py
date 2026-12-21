"""Device protocol messages (docs/display-protocol.md, protocol/v1/schemas) and safe JSON.

Everything a device sends is validated here before anything acts on it: size,
nesting depth, control characters, then the schema. Unknown members are
ignored; unknown enum values are mapped as §1.4 and the field notes say.
"""

from __future__ import annotations

import json
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from pixelhub.devices.capabilities import U32, Button, SemVer

PROTOCOL_VERSION: Final = 1
SUBPROTOCOL: Final = "pixelhub.device.v1"
BASE_PATH: Final = "/api/device/v1"

REGISTER_BODY_LIMIT = 8 * 1024
SMALL_BODY_LIMIT = 4 * 1024
WS_TEXT_LIMIT = 4 * 1024
MAX_DEPTH = 8


class ProtocolError(Exception):
    """An error the device API answers with ``{"detail", "code"}`` (§12.3)."""

    def __init__(
        self, status: int, code: str, detail: str, retry_after: float | None = None
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail[:200]
        self.retry_after = retry_after


def _depth_ok(text: str) -> bool:
    """Nesting depth of JSON ``text`` is at most ``MAX_DEPTH`` (checked before parsing)."""
    depth = 0
    in_string = escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                return False
        elif ch in "]}":
            depth -= 1
    return True


def _clean(value: object) -> bool:
    """No string (key or value) contains U+0000-U+001F."""
    if isinstance(value, str):
        return not any(ord(ch) < 0x20 for ch in value)  # noqa: PLR2004
    if isinstance(value, dict):
        return all(_clean(k) and _clean(v) for k, v in value.items())
    if isinstance(value, list):
        return all(_clean(v) for v in value)
    return True


def load_json(body: bytes, limit: int) -> dict[str, Any]:
    """Decode a device's JSON object within ``limit`` bytes and the §12.1 rules."""
    if len(body) > limit:
        raise ProtocolError(413, "too_large", f"body larger than {limit} bytes")
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ProtocolError(400, "bad_json", "body is not UTF-8") from exc
    if not _depth_ok(text):
        raise ProtocolError(400, "bad_json", f"JSON nested deeper than {MAX_DEPTH}")
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise ProtocolError(400, "bad_json", f"malformed JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ProtocolError(400, "bad_json", "expected a JSON object")
    if not _clean(value):
        raise ProtocolError(400, "bad_json", "control characters in strings")
    return value


class _Message(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, strict=True)


CommandId = Annotated[
    str, StringConstraints(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
]
Coordinate = Annotated[int, Field(ge=0, le=4095)]
WakeReason = Literal[
    "power_on", "timer", "button", "touch", "reset", "watchdog", "brownout", "panic", "ota", "other"
]
_WAKE_REASONS = frozenset(WakeReason.__args__)  # type: ignore[attr-defined]


class CommandDone(_Message):
    id: CommandId
    result: Literal["ok", "unsupported", "error"]


class DeviceError(_Message):
    uptime_s: U32
    code: Annotated[str, StringConstraints(min_length=1, max_length=32, pattern=r"^[a-z0-9_]+$")]
    message: Annotated[str, StringConstraints(max_length=120)]


class StatusReport(_Message):
    """``POST status`` and the WebSocket ``status`` message (§5.5)."""

    frame_id_shown: Annotated[int, Field(ge=1, le=4294967295)] | None = None
    etag_shown: Annotated[str, StringConstraints(max_length=66)] | None = None
    firmware_version: SemVer
    uptime_s: U32
    wake_reason: WakeReason
    boot_count: U32 | None = None
    rssi_dbm: Annotated[int, Field(ge=-127, le=0)] | None = None
    battery_mv: Annotated[int, Field(ge=0, le=20000)] | None = None
    battery_pct: Annotated[int, Field(ge=0, le=100)] | None = None
    charging: bool | None = None
    free_heap_bytes: U32 | None
    min_free_heap_bytes: U32 | None = None
    free_psram_bytes: U32 | None = None
    commands_done: tuple[CommandDone, ...] = Field(default=(), max_length=8, strict=False)
    errors: tuple[DeviceError, ...] = Field(default=(), max_length=8, strict=False)


def parse_status(raw: dict[str, Any]) -> StatusReport:
    """Unknown ``wake_reason`` values count as ``other`` (§5.5)."""
    reason = raw.get("wake_reason")
    if isinstance(reason, str) and reason not in _WAKE_REASONS:
        raw = {**raw, "wake_reason": "other"}
    return StatusReport.model_validate(raw)


# -- input (§9) --------------------------------------------------------------------------

T_MS = Annotated[int, Field(ge=0, le=4294967295)]


class Tap(_Message):
    kind: Literal["tap"]
    x: Coordinate
    y: Coordinate
    t_ms: T_MS


class LongPress(_Message):
    kind: Literal["long_press"]
    x: Coordinate
    y: Coordinate
    t_ms: T_MS


class Swipe(_Message):
    kind: Literal["swipe"]
    direction: Literal["left", "right", "up", "down"]
    x: Coordinate
    y: Coordinate
    x_end: Coordinate
    y_end: Coordinate
    t_ms: T_MS


class Touch(_Message):
    kind: Literal["touch"]
    phase: Literal["down", "move", "up"]
    id: Annotated[int, Field(ge=0, le=9)]
    x: Coordinate
    y: Coordinate
    t_ms: T_MS


class ButtonPress(_Message):
    kind: Literal["button"]
    button: Button
    action: Literal["press", "long_press", "release"]
    t_ms: T_MS


class NamedAction(_Message):
    kind: Literal["action"]
    name: Literal["next", "previous", "select", "back", "home", "refresh"]
    t_ms: T_MS


InputItem = Annotated[
    Tap | LongPress | Swipe | Touch | ButtonPress | NamedAction, Field(discriminator="kind")
]
_INPUT_KINDS = frozenset({"tap", "long_press", "swipe", "touch", "button", "action"})
MAX_EVENTS = 32


class InputBatch(_Message):
    events: tuple[InputItem, ...] = Field(max_length=MAX_EVENTS, strict=False)


def parse_input(raw: dict[str, Any]) -> InputBatch:
    """1-32 events; events of a kind this server does not know are skipped (§1.4)."""
    events = raw.get("events")
    if not isinstance(events, list) or not 1 <= len(events) <= MAX_EVENTS:
        raise ProtocolError(422, "bad_input", f"events must be a list of 1-{MAX_EVENTS} events")
    known = [e for e in events if not isinstance(e, dict) or e.get("kind") in _INPUT_KINDS]
    return InputBatch.model_validate({"events": known})


# -- WebSocket messages (§6) -------------------------------------------------------------


class WsHello(_Message):
    type: Literal["hello"]
    protocol: Literal[1]
    firmware_version: SemVer
    last_frame_id: Annotated[int, Field(ge=1, le=4294967295)] | None
    config_version: Annotated[int, Field(ge=1, le=4294967295)] | None
    credits: Annotated[int, Field(ge=1, le=4)]
    max_message_bytes: Annotated[int, Field(ge=1024, le=1048576)]


class WsAck(_Message):
    type: Literal["ack"]
    frame_id: Annotated[int, Field(ge=1, le=4294967295)]
    result: Literal["shown", "skipped", "error"]
    error: (
        Literal[
            "crc_mismatch",
            "decode_error",
            "bad_header",
            "unsupported",
            "too_large",
            "out_of_memory",
        ]
        | None
    ) = None


class WsCommandResult(_Message):
    type: Literal["command_result"]
    id: CommandId
    result: Literal["ok", "unsupported", "error"]
    detail: Annotated[str, StringConstraints(max_length=200)] | None = None


class WsStatus(_Message):
    type: Literal["status"]
    status: dict[str, Any] = Field(strict=False)


class WsInput(_Message):
    type: Literal["input"]
    events: list[Any] = Field(strict=False)


# -- commands (§10) ----------------------------------------------------------------------

CommandName = Literal["set_brightness", "restart", "identify", "refetch_config"]


class Command(_Message):
    """A command for a device: in ``config.commands`` (pull) or a ``command`` message (push)."""

    id: CommandId
    command: CommandName
    value: Annotated[int, Field(ge=0, le=100)] | None = None
    duration_s: Annotated[int, Field(ge=1, le=600)] | None = None
    pattern: Literal["flash", "test_pattern"] | None = None

    def document(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True)
