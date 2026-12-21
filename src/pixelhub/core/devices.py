"""Network devices: pairing, tokens, config documents, pull frames, status, input, commands.

The device API (``pixelhub.api.device``) only translates HTTP and WebSocket
messages to calls on this class; docs/display-protocol.md is the contract.
Tokens are stored as SHA-256 hashes; everything a device reports lives in
memory, bounded (``DeviceLink``), so check-ins never write to the SD card.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import math
import secrets
import time
from collections import deque
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pixelhub import __version__
from pixelhub.core.errors import ConfigInvalidError, SettingsError
from pixelhub.core.targets import TargetRuntime, TargetService, new_target_id
from pixelhub.devices.capabilities import parse_capabilities
from pixelhub.devices.link import DeviceLink, clamp_next_poll
from pixelhub.devices.pairing import (
    POLL_INTERVAL_S,
    Approved,
    Pairing,
    PairingError,
    format_code,
    hash_secret,
    new_token,
)
from pixelhub.devices.profiles import UnknownProfileError, parse_profile
from pixelhub.devices.protocol import (
    PROTOCOL_VERSION,
    ButtonPress,
    Command,
    LongPress,
    NamedAction,
    ProtocolError,
    Swipe,
    Tap,
)
from pixelhub.devices.targets import (
    MAX_TARGETS,
    SWIPES,
    Assignment,
    FollowMain,
    ShowApp,
    ShowPlaylist,
    StoredTarget,
    TargetSettings,
    WeeklySchedule,
)
from pixelhub.displays import to_panel
from pixelhub.engine.tasks import cancel_and_wait, spawn
from pixelhub.scheduler.model import AutomationSettings, reference_errors
from pixelhub.store import DeviceToken, TargetRecord

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import tzinfo

    from pixelhub.core.targets import Host
    from pixelhub.devices.capabilities import Compression, DisplayCapabilities, PixelFormat
    from pixelhub.devices.link import PulledFrame
    from pixelhub.devices.pairing import PendingDevice
    from pixelhub.devices.protocol import InputBatch, InputItem, StatusReport
    from pixelhub.sdk import InputAction

log = logging.getLogger(__name__)

Action = tuple["InputAction", int | None, int | None]

SERVER_SETTING = "server"
REVOKED_MEMORY = 64
STATUS_INTERVAL_S = 60
HEARTBEAT_S = 20
INPUT_RENDER_WAIT_S = 1.0
"""How long ``POST input`` waits for the app to render the effect of a press."""
NEXT_POLL_MARGIN_S = 1
"""Wake a second after the frame is expected to change, so the new frame is there."""
FULL_REFRESH_EVERY = 20
CONTROL_QUEUE = 16
DST_SEARCH_DAYS = 400


class ServerIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^srv_[0-9a-f]{16}$")


class DeviceNotFoundError(LookupError):
    pass


class AssignmentConflictError(ValueError):
    """The screen changed since this editor loaded its assignment."""


class PairingCodeError(ValueError):
    """The typed code matches no device waiting to pair (message is user-facing)."""


@dataclass(frozen=True, slots=True)
class ConfigChoice:
    """The transport, format and compression the server uses for a device."""

    mode: Literal["pull", "push"]
    format: PixelFormat
    compression: Compression
    window_bits: int
    max_frame_rate: float


class PushHandle:
    """The server's side of one device WebSocket: control messages and a close request."""

    def __init__(self) -> None:
        self.control: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=CONTROL_QUEUE)
        self.close_code: int | None = None
        self.closing = asyncio.Event()

    def send(self, message: dict[str, Any]) -> None:
        if self.control.full():
            self.control.get_nowait()  # bounded: the oldest control message is dropped
        self.control.put_nowait(message)

    def close(self, code: int) -> None:
        if self.close_code is None:
            self.close_code = code
            self.closing.set()


def choose(caps: DisplayCapabilities, settings: TargetSettings) -> ConfigChoice:
    modes = caps.transport.modes
    mode = settings.transport if settings.transport in modes else modes[0]
    fmt = (
        settings.pixel_format
        if settings.pixel_format in caps.pixel_formats
        else caps.pixel_formats[0]
    )
    if settings.compression in caps.compression:
        compression: Compression = settings.compression
    else:
        compression = next(c for c in ("deflate", "rle", "none") if c in caps.compression)
    rate = min(caps.max_frame_rate, settings.max_frame_rate or 10.0)
    return ConfigChoice(mode, fmt, compression, caps.transport.deflate_window_bits, rate)


def next_offset_change(now: datetime, zone: tzinfo) -> datetime | None:
    """The next UTC offset change (DST) of ``zone`` within about a year, to the minute."""
    offset = now.astimezone(zone).utcoffset()
    day = timedelta(days=1)
    for n in range(1, DST_SEARCH_DAYS):
        later = now + n * day
        if later.astimezone(zone).utcoffset() != offset:
            low, high = later - day, later
            while high - low > timedelta(minutes=1):
                mid = low + (high - low) / 2
                if mid.astimezone(zone).utcoffset() == offset:
                    low = mid
                else:
                    high = mid
            return high.replace(second=0, microsecond=0)
    return None


def _rfc3339(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def upright(x: int, y: int, width: int, height: int, orientation: int) -> tuple[int, int]:
    """§7.1: native touch coordinates to upright ones for a panel ``width x height`` (native)."""
    if orientation == 90:  # noqa: PLR2004
        return height - 1 - y, x
    if orientation == 180:  # noqa: PLR2004
        return width - 1 - x, height - 1 - y
    if orientation == 270:  # noqa: PLR2004
        return y, width - 1 - x
    return x, y


class DeviceService:
    def __init__(
        self,
        host: Host,
        targets: TargetService,
        *,
        brightness: Callable[[], int],
        zone: Callable[[], tuple[tzinfo, str | None]],
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._host = host
        self._targets = targets
        self._brightness = brightness
        self._zone = zone
        self.monotonic = monotonic
        self.pairing = Pairing(host.clock.now, monotonic)
        self._tokens: dict[str, str] = {}
        """Token hash -> target id."""
        self._keys: dict[str, DeviceToken] = {}
        """Target id -> its token record."""
        self._revoked: deque[str] = deque(maxlen=REVOKED_MEMORY)
        self._sockets: dict[str, PushHandle] = {}
        self._tasks: list[asyncio.Task[None]] = []
        self._contact = asyncio.Event()
        self.configuration_lock = asyncio.Lock()
        """Keep target writes out of the gap between restoring their records and runtimes."""
        self.server_id = self._server_identity()

    def _server_identity(self) -> str:
        raw = self._host.store.settings().get(SERVER_SETTING)
        try:
            return ServerIdentity.model_validate(raw).id
        except ValidationError:
            identity = ServerIdentity(id=f"srv_{secrets.token_hex(8)}")
            self._host.store.put_setting(SERVER_SETTING, identity.model_dump())
            return identity.id

    # -- lifecycle -----------------------------------------------------------------------

    def load(self) -> None:
        """Register every stored target with the target service (tokens from the store)."""
        tokens = {t.target_id: t for t in self._host.store.device_tokens()}
        for target in self._targets.load():
            token = tokens.get(target.id) if target.kind == "device" else None
            link = None
            if token is not None:
                self._tokens[token.token_hash] = target.id
                self._keys[target.id] = token
                link = DeviceLink(target.id, self.monotonic)
            self._targets.add(target, link)

    def start(self) -> None:
        self._tasks = [
            spawn(self._watch(), name="pixelhub-device-watch"),
            spawn(self._follow_main(), name="pixelhub-device-config"),
        ]

    async def stop(self) -> None:
        for handle in self._sockets.values():
            handle.close(1001)
        for task in self._tasks:
            await cancel_and_wait(task)
        self._tasks = []

    async def _follow_main(self) -> None:
        """Brightness that follows the main display changes device configs."""
        display = self._host.display
        while True:
            seen = display.value
            await display.wait_change(seen)
            if display.value.brightness != seen.brightness:
                await self.refresh_all()

    # -- public info (§11) ---------------------------------------------------------------

    def info(self) -> dict[str, Any]:
        return {
            "server_id": self.server_id,
            "name": "PixelHub",
            "version": __version__,
            "protocol_versions": [PROTOCOL_VERSION],
            "time": _rfc3339(self._host.clock.now()),
            "pairing_open": True,
        }

    # -- pairing (§3) --------------------------------------------------------------------

    @staticmethod
    def _capabilities(body: dict[str, Any]) -> DisplayCapabilities:
        raw = body.get("capabilities")
        try:
            caps = parse_capabilities(raw)
        except ValidationError as exc:
            raise ProtocolError(422, "bad_capabilities", _first_error(exc)) from exc
        return caps

    def register(self, body: dict[str, Any], address: str) -> dict[str, Any]:
        caps = self._capabilities(body)
        try:
            entry, secret = self.pairing.register(caps, address)
        except PairingError as exc:
            raise ProtocolError(exc.status, exc.code, exc.detail, exc.retry_after) from exc
        self._host.events.emit(
            "device.pairing", f"Display waiting to pair: {caps.model} from {address}"
        )
        return {
            "pairing_id": entry.pairing_id,
            "code": format_code(entry.code),
            "poll_secret": secret,
            "expires_in_s": round((entry.expires_at - entry.created_at).total_seconds()),
            "poll_interval_s": POLL_INTERVAL_S,
            "server_id": self.server_id,
        }

    async def poll(self, pairing_id: str, secret: str | None, address: str) -> dict[str, Any]:
        try:
            entry = self.pairing.poll(pairing_id, secret, address)
            if entry.state != "collected":
                left = (entry.expires_at - self._host.clock.now()).total_seconds()
                return {
                    "status": "pending",
                    "expires_in_s": max(0, math.floor(left)),
                    "poll_interval_s": POLL_INTERVAL_S,
                }
            token = self.pairing.take_token(entry)
        except PairingError as exc:
            raise ProtocolError(exc.status, exc.code, exc.detail, exc.retry_after) from exc
        assert entry.target_id is not None  # noqa: S101 - set on approval
        await asyncio.to_thread(self._host.store.set_token_collector, entry.target_id, address)
        if (record := self._keys.get(entry.target_id)) is not None:
            self._keys[entry.target_id] = replace(record, collected_from=address)
        runtime = self._targets.get(entry.target_id)
        if runtime is not None and runtime.link is not None:
            runtime.link.note(self._host.clock.now(), f"token collected from {address}")
        return {
            "status": "approved",
            "token": token,
            "device_key": entry.device_key,
            "name": entry.name,
            "server_id": self.server_id,
        }

    def pending(self) -> list[PendingDevice]:
        return self.pairing.pending()

    async def approve(self, code: str, name: str, group: str, replace: str | None) -> TargetRuntime:
        """Pair the device showing ``code``: a new target (or ``replace``'s settings)."""
        async with self.configuration_lock:
            return await self._approve(code, name, group, replace)

    async def _approve(
        self, code: str, name: str, group: str, replace: str | None
    ) -> TargetRuntime:
        entry = self.pairing.find_code(code)
        if entry is None:
            raise PairingCodeError(
                "No device is waiting with that code. Check the code on the device's screen; "
                "codes expire after 10 minutes."
            )
        old = self._targets.get(replace) if replace else None
        if replace and old is None:
            raise DeviceNotFoundError(replace)
        if old is None and len(self._targets.all()) >= MAX_TARGETS:
            raise PairingCodeError(f"at most {MAX_TARGETS} displays can be managed")
        caps = entry.capabilities
        settings = _default_settings(caps)
        assignment: Any = FollowMain()
        if old is not None:
            orientation = old.target.settings.orientation
            if orientation not in caps.orientations:
                orientation = settings.orientation
            settings = old.target.settings.model_copy(update={"orientation": orientation})
            assignment = old.target.assignment
            group = group or old.target.group
        target = StoredTarget(
            id=new_target_id("dev"),
            name=name,
            group=group,
            kind="device",
            capabilities=caps,
            settings=settings,
            assignment=assignment,
            app_configs=old.target.app_configs if old else {},
        )
        token = new_token()
        record = DeviceToken(
            target.id,
            hash_secret(token),
            f"dev_{secrets.token_hex(4)}",
            self._host.clock.now(),
            "",
        )
        if old is not None:
            await self._delete(old.id)
        await asyncio.to_thread(
            self._host.store.pair_device,
            TargetRecord(target.id, target.model_dump(mode="json")),
            record,
        )
        self._tokens[record.token_hash] = target.id
        self._keys[target.id] = record
        runtime = self._targets.add(target, DeviceLink(target.id, self.monotonic))
        self.pairing.approve(entry, Approved(token, record.device_key, name, target.id))
        await self._refresh_config(runtime)
        assert runtime.link is not None  # noqa: S101
        runtime.link.note(
            self._host.clock.now(), f"paired; waiting for the device at {entry.address}"
        )
        self._host.events.emit("settings.changed", f"Display {name} paired ({caps.model})")
        return runtime

    def reject(self, pairing_id: str) -> bool:
        return self.pairing.reject(pairing_id)

    def awaiting_collection(self, target_id: str) -> bool:
        """Approved, but the device has not fetched its token yet."""
        return self.pairing.awaiting_collection(target_id)

    # -- authentication (§9.4) -----------------------------------------------------------

    def authenticate(self, authorization: str | None, address: str | None) -> TargetRuntime:
        """The device a bearer token belongs to; ``ProtocolError`` 401 otherwise."""
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise ProtocolError(401, "auth_required", "device token required")
        token_hash = hash_secret(token.strip())
        target_id = self._tokens.get(token_hash)
        runtime = self._targets.get(target_id) if target_id else None
        if runtime is None or runtime.link is None:
            if token_hash in self._revoked:
                raise ProtocolError(401, "token_revoked", "device token revoked")
            raise ProtocolError(401, "token_unknown", "unknown device token")
        now = self._host.clock.now()
        if runtime.link.contact(now, address):
            self._host.events.emit("display.connected", f"Display {runtime.target.name} is back")
        self._contact.set()
        return runtime

    def limit(self, runtime: TargetRuntime, name: str) -> None:
        assert runtime.link is not None  # noqa: S101 - authenticated
        if (wait := runtime.link.limited(name)) is not None:
            raise ProtocolError(429, "rate_limited", f"too many {name} requests", wait)

    # -- config (§4) ---------------------------------------------------------------------

    async def refresh_capabilities(self, runtime: TargetRuntime, body: dict[str, Any]) -> None:
        """Refresh a paired board after a cold boot, without replacing its identity."""
        caps = self._capabilities(body)
        async with self.configuration_lock:
            link = runtime.link
            if runtime.removed or link is None or self._targets.get(runtime.id) is not runtime:
                raise ProtocolError(401, "token_revoked", "device token revoked")
            old = runtime.capabilities
            if old == caps:
                return
            if self.socket_open(runtime.id):
                raise ProtocolError(409, "device_busy", "disconnect the display stream first")
            if (old.id, old.model, old.technology, old.native_size, old.colour) != (
                caps.id,
                caps.model,
                caps.technology,
                caps.native_size,
                caps.colour,
            ):
                raise ProtocolError(409, "device_changed", "pair changed display hardware again")
            if PROTOCOL_VERSION not in caps.transport.protocol_versions:
                raise ProtocolError(422, "bad_capabilities", "protocol v1 is required")
            target = runtime.target.model_copy(update={"capabilities": caps})
            errors = self._check(target, target.settings, target.assignment)
            if errors:
                raise ProtocolError(409, "config_conflict", errors[0]["msg"])
            await self._targets.save(target)
            self._targets.replace(target)
            link.pulled = None
            link.previous_image = None
            link.full_refresh_due = link.resend_full = True
            await self._refresh_config(runtime)
            link.note(self._host.clock.now(), "capabilities updated after boot")

    def choice(self, runtime: TargetRuntime) -> ConfigChoice:
        return choose(runtime.capabilities, runtime.target.settings)

    def brightness(self, runtime: TargetRuntime) -> int | None:
        if not runtime.capabilities.brightness_control:
            return None
        own = runtime.target.settings.brightness
        return own if own is not None else self._brightness()

    def config_document(self, runtime: TargetRuntime, *, with_time: bool = True) -> dict[str, Any]:
        target, caps = runtime.target, runtime.capabilities
        choice = self.choice(runtime)
        link = runtime.link
        now = self._host.clock.now()
        commands = link.pending_commands(now) if link is not None and choice.mode == "pull" else []
        sleep_policy = (
            "awake" if choice.mode == "push" else "deep_sleep" if caps.deep_sleep else "light_sleep"
        )
        document: dict[str, Any] = {
            "config_version": target.config_version,
            "name": target.name,
            "mode": choice.mode,
            "orientation": target.settings.orientation,
            "brightness": self.brightness(runtime),
            "pixel_format": choice.format,
            "compression": choice.compression,
            "deflate_window_bits": choice.window_bits,
            "poll_interval_s": target.settings.refresh_interval_s,
            "status_interval_s": STATUS_INTERVAL_S,
            "max_frame_rate": choice.max_frame_rate,
            "max_bandwidth_bps": 0,
            "full_refresh_every": FULL_REFRESH_EVERY if caps.technology == "eink" else None,
            "sleep": {"policy": sleep_policy, "quiet": None},
            "input": {"raw_touch": False},
            "heartbeat_s": HEARTBEAT_S,
            "commands": [c.document() for c in commands],
        }
        if with_time:
            zone, name = self._zone()
            change = next_offset_change(now, zone)
            offset = now.astimezone(zone).utcoffset() or timedelta(0)
            document["time"] = {
                "server_time": _rfc3339(now),
                "timezone": name,
                "utc_offset_s": int(offset.total_seconds()),
                "next_offset_change": _rfc3339(change) if change else None,
            }
        return document

    async def refresh_config(self, runtime: TargetRuntime) -> None:
        """Number a changed config document and tell a connected push device about it."""
        async with self.configuration_lock:
            if not runtime.removed:
                await self._refresh_config(runtime)

    async def _refresh_config(self, runtime: TargetRuntime) -> None:
        if runtime.target.kind != "device":
            return
        document = self.config_document(runtime, with_time=False)
        del document["config_version"]
        zone_name = self._zone()[1]
        digest = hashlib.sha256(
            json.dumps([document, zone_name], sort_keys=True).encode()
        ).hexdigest()[:32]
        target = runtime.target
        if digest == target.config_digest:
            return
        version = target.config_version + 1 if target.config_digest else target.config_version
        updated = target.model_copy(update={"config_version": version, "config_digest": digest})
        await self._targets.save(updated)
        runtime.target = updated
        handle = self._sockets.get(target.id)
        if handle is not None:
            if self.choice(runtime).mode == "pull":
                handle.close(4004)
            else:
                handle.send({"type": "config", "config": self.config_document(runtime)})

    async def refresh_all(self) -> None:
        for runtime in self._targets.all():
            if isinstance(runtime.target.assignment, WeeklySchedule):
                runtime.poke.set()  # a change of time zone also applies to virtual screens
            if runtime.link is not None:
                await self.refresh_config(runtime)

    # -- pull frames (§5) ----------------------------------------------------------------

    def pull(self, runtime: TargetRuntime) -> tuple[PulledFrame, int, bool]:
        """The current frame, the seconds until the device's next wake, and whether it must
        be sent even if the device already shows it (a ``refresh`` action)."""
        link = runtime.link
        latest = runtime.latest
        if link is None or latest is None:
            raise ProtocolError(503, "unavailable", "no frame rendered yet", 2)
        choice = self.choice(runtime)
        frame = link.pull_frame(
            latest,
            lambda: to_panel(latest, runtime.target.settings.orientation).to_image(),
            rendered_at=latest.rendered_at,
            fmt=choice.format,
            compression=choice.compression,
            window_bits=choice.window_bits,
            eink=runtime.capabilities.technology == "eink",
        )
        now = self._host.clock.now()
        seconds = self.next_poll(runtime, now)
        if link.expect_change:
            link.expect_change = False
            if frame.frame_id == link.served_frame_id:  # input applied, frame not ready yet
                seconds = clamp_next_poll(0, runtime.capabilities.min_refresh_interval_s, seconds)
        force = link.resend_full
        if force:
            link.resend_full = False
            frame = replace(frame, full_refresh=True)
        link.served_frame_id = frame.frame_id
        link.schedule_next(now, seconds)
        link.frames_sent += 1
        link.last_frame_at = now
        return frame, seconds, force

    def next_poll(self, runtime: TargetRuntime, now: datetime) -> int:
        """§5.3: until the frame is expected to change, clamped to the device's limits."""
        interval = runtime.target.settings.refresh_interval_s
        wishes = [self._targets.next_switch(runtime)]
        if runtime.attachment is not None:
            wishes.append(self._host.engine.next_change(runtime.attachment))
        upcoming = [w for w in wishes if w is not None and w > now]
        seconds: float = interval
        if upcoming:
            seconds = (min(upcoming) - now).total_seconds() + NEXT_POLL_MARGIN_S
        return clamp_next_poll(seconds, runtime.capabilities.min_refresh_interval_s, interval)

    # -- status and input ----------------------------------------------------------------

    async def status(self, runtime: TargetRuntime, report: StatusReport) -> None:
        assert runtime.link is not None  # noqa: S101
        if runtime.link.record_status(self._host.clock.now(), report):
            await self.refresh_config(runtime)  # done commands leave config.commands (§10.1)

    async def input(self, runtime: TargetRuntime, batch: InputBatch, *, wait: bool) -> bool:
        """Apply events (excess beyond the §9.3 rate is dropped). True if the frame is
        expected to change; with ``wait``, first give the app up to ``INPUT_RENDER_WAIT_S``
        to render it, so a pull device that posts input before ``GET frame`` (§5.4) sees
        the result in the same wake."""
        link = runtime.link
        assert link is not None  # noqa: S101
        if not runtime.target.settings.accept_input:
            return False
        changes = False
        seen = runtime.frames.value
        now = self._host.clock.now()
        for event in batch.events:
            if link.limited("input_events") is not None:
                break
            action = self._action(runtime, event)
            if action is None:
                continue
            acted = self._targets.act(runtime, *action)
            link.note(now, f"input {event.kind}: {acted.text}")
            changes = changes or acted.changes
        if changes:
            link.expect_change = True
            if wait and not link.resend_full:
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(INPUT_RENDER_WAIT_S):
                        await runtime.frames.wait_change(seen)
        return changes

    def quick_poll(self, runtime: TargetRuntime) -> int:
        """The shortest sleep the device allows: the input reply's Next-Poll (§9.1)."""
        return clamp_next_poll(0, runtime.capabilities.min_refresh_interval_s, 1)

    def _action(self, runtime: TargetRuntime, event: InputItem) -> Action | None:
        """§9.2: a device event as a named action, in upright coordinates."""
        caps, orientation = runtime.capabilities, runtime.target.settings.orientation
        size = (caps.native_width, caps.native_height)
        settings = runtime.target.settings
        x: int | None = None
        y: int | None = None
        if isinstance(event, Tap | LongPress):
            if event.x >= size[0] or event.y >= size[1]:
                return None
            x, y = upright(event.x, event.y, *size, orientation)
            action = settings.input_action(event.kind)
        elif isinstance(event, Swipe):
            sx, sy = upright(event.x, event.y, *size, orientation)
            ex, ey = upright(event.x_end, event.y_end, *size, orientation)
            if (sx, sy) == (ex, ey):
                return None
            if abs(ex - sx) >= abs(ey - sy):
                direction = "left" if ex < sx else "right"
            else:
                direction = "up" if ey < sy else "down"
            action = settings.input_action(SWIPES[direction])
        elif isinstance(event, ButtonPress) and event.action == "press":
            action = settings.input_action(event.button)
        elif isinstance(event, NamedAction):
            action = event.name
        else:
            # Raw touch phases need raw_touch, which v1 configs never ask for.
            return None
        return (action, x, y) if action is not None else None

    # -- commands (§10) ------------------------------------------------------------------

    async def command(self, runtime: TargetRuntime, name: str, **params: int | str) -> Command:
        link = runtime.link
        if link is None:
            raise DeviceNotFoundError(runtime.id)
        command = Command.model_validate(
            {"id": f"c{secrets.token_hex(4)}", "command": name, **params}
        )
        link.add_command(self._host.clock.now(), command)
        handle = self._sockets.get(runtime.id)
        if handle is not None:
            handle.send({"type": "command", **command.document()})
        else:
            await self.refresh_config(runtime)
        link.note(self._host.clock.now(), f"command {name} queued ({command.id})")
        return command

    # -- managing targets ----------------------------------------------------------------

    def runtime(self, target_id: str) -> TargetRuntime:
        runtime = self._targets.get(target_id)
        if runtime is None:
            raise DeviceNotFoundError(target_id)
        return runtime

    async def create_virtual(self, profile_id: str, name: str | None) -> TargetRuntime:
        """A virtual display with a built-in (or custom-size) profile, to try layouts."""
        try:
            profile = parse_profile(profile_id)
        except UnknownProfileError as exc:
            raise SettingsError(str(exc)) from exc
        async with self.configuration_lock:
            if len(self._targets.all()) >= MAX_TARGETS:
                raise SettingsError(f"at most {MAX_TARGETS} displays can be managed")
            caps = profile.capabilities
            target = StoredTarget(
                id=new_target_id("virt"),
                name=name or profile.label,
                kind="virtual",
                profile=profile.id,
                capabilities=caps,
                settings=_default_settings(caps).model_copy(
                    update={"orientation": profile.orientation}
                ),
            )
            await self._targets.save(target)
            runtime = self._targets.add(target, None)
        self._host.events.emit("settings.changed", f"Virtual display {target.name} added")
        return runtime

    def _check(
        self, target: StoredTarget, settings: TargetSettings, assignment: Assignment
    ) -> list[dict[str, Any]]:
        caps = target.capabilities
        errors: list[dict[str, Any]] = []

        def error(loc: list[str], message: str) -> None:
            errors.append({"loc": ["body", *loc], "msg": message, "type": "value_error"})

        if settings.orientation not in caps.orientations:
            error(["settings", "orientation"], "this display cannot be mounted that way")
        if settings.pixel_format not in ("auto", *caps.pixel_formats):
            error(["settings", "pixel_format"], "the display does not support this format")
        if settings.compression not in ("auto", *caps.compression):
            error(["settings", "compression"], "the display cannot decode this compression")
        if settings.transport not in ("auto", *caps.transport.modes):
            error(["settings", "transport"], "the display does not support this transport")
        if (
            isinstance(assignment, ShowApp)
            and assignment.app not in self._host.engine.registry.apps
        ):
            error(["assignment", "app"], f"app {assignment.app!r} is not installed")
        if isinstance(assignment, ShowPlaylist) and assignment.playlist not in {
            p.id for p in self._host.automation.playlists
        }:
            error(["assignment", "playlist"], f"no playlist {assignment.playlist!r}")
        if isinstance(assignment, WeeklySchedule):
            schedule = AutomationSettings(
                default=assignment.default,
                rules=assignment.rules,
                playlists=self._host.automation.playlists,
            )
            errors.extend(
                reference_errors(
                    schedule,
                    set(self._host.engine.registry.apps),
                    has_location=False,
                    prefix=["assignment"],
                )
            )
        return errors

    async def update(
        self,
        target_id: str,
        *,
        name: str | None,
        group: str | None,
        settings: TargetSettings | None,
        assignment: Assignment | None,
        expected_assignment: Assignment | None = None,
    ) -> TargetRuntime:
        async with self.configuration_lock:
            runtime = self.runtime(target_id)
            target = runtime.target
            if expected_assignment is not None and expected_assignment != target.assignment:
                raise AssignmentConflictError(target_id)
            name = target.name if name is None else name
            group = target.group if group is None else group
            settings = settings or target.settings
            assignment = assignment or target.assignment
            if errors := self._check(target, settings, assignment):
                raise ConfigInvalidError(errors)
            updated = target.model_copy(
                update={
                    "name": name,
                    "group": group,
                    "settings": settings,
                    "assignment": assignment,
                }
            )
            if updated == target:
                return runtime
            await self._targets.save(updated)
            self._targets.replace(updated)
            await self._refresh_config(runtime)
        self._host.events.emit("settings.changed", f"Display {name} settings saved")
        return runtime

    async def set_group(
        self,
        group: str | None,
        expected: dict[str, tuple[Assignment, int | None]],
        assignment: Assignment | None,
        brightness: int | Literal["keep", "main"],
    ) -> None:
        """Apply a reviewed room or whole-house change to independent targets together."""
        async with self.configuration_lock:
            members = [
                runtime
                for runtime in self._targets.all()
                if group is None or runtime.target.group == group
            ]
            if not members or {runtime.id for runtime in members} != expected.keys():
                raise AssignmentConflictError("membership")
            updates = []
            for runtime in members:
                target = runtime.target
                if expected[target.id] != (target.assignment, target.settings.brightness):
                    raise AssignmentConflictError(target.id)
                if target.kind == "device" and (
                    self.token_info(target.id) is None or self.awaiting_collection(target.id)
                ):
                    raise SettingsError(f"Finish pairing {target.name} before applying changes.")
                if isinstance(
                    assignment, ShowApp
                ) and assignment.app not in self._targets.available(runtime):
                    raise SettingsError(f"Enable {assignment.app} for {target.name} first.")
                settings = target.settings
                if brightness != "keep" and runtime.capabilities.brightness_control:
                    settings = settings.model_copy(
                        update={"brightness": None if brightness == "main" else brightness}
                    )
                content = assignment or target.assignment
                if errors := self._check(target, settings, content):
                    raise ConfigInvalidError(errors)
                updated = target.model_copy(update={"assignment": content, "settings": settings})
                if updated != target:
                    updates.append(updated)
            if not updates:
                return
            await self._save_together(updates)
        self._host.events.emit("settings.changed", f"Group updated on {len(updates)} displays")

    async def _save_together(self, updates: list[StoredTarget]) -> None:
        """Publish only after the complete selection has committed under configuration_lock."""
        records = [TargetRecord(t.id, t.model_dump(mode="json")) for t in updates]
        await asyncio.to_thread(self._host.store.update_targets, records)
        runtimes = [self._targets.replace(t) for t in updates]
        for runtime in runtimes:
            await self._refresh_config(runtime)

    async def set_panorama(
        self, panels: list[tuple[str, Assignment]], options: dict[str, Any]
    ) -> None:
        """Check the whole selection before committing the left-to-right panel order."""
        if (
            len(panels) not in range(2, 5)
            or len({key for key, _ in panels}) != len(panels)
            or any(key == "main" for key, _ in panels)
        ):
            raise SettingsError("Choose two to four different independent displays.")
        app = "living_city"
        async with self.configuration_lock:
            updates: list[StoredTarget] = []
            geometry = None
            for index, (key, expected) in enumerate(panels, 1):
                runtime = self.runtime(key)
                target, view = runtime.target, runtime.view
                if target.kind == "device" and (
                    self.token_info(key) is None or self.awaiting_collection(key)
                ):
                    raise SettingsError("Finish pairing all displays before saving a panorama.")
                if target.assignment != expected:
                    raise AssignmentConflictError(key)
                size = (view.width, view.height, view.profile)
                if view.paper or view.tone != "colour" or geometry not in (None, size):
                    raise SettingsError(
                        "Choose matching colour displays of the same size and type."
                    )
                if app not in self._targets.available(runtime):
                    raise SettingsError("Enable Living city for these displays first.")
                geometry = size
                configured = self._host.configured_app(
                    app, {**options, "panel": index, "panels": len(panels)}
                )
                config = configured.plugin.config.model_dump(mode="json")
                updates.append(
                    target.model_copy(
                        update={
                            "assignment": ShowApp(app=app),
                            "app_configs": {**target.app_configs, app: config},
                        }
                    )
                )
            await self._save_together(updates)
        self._host.events.emit(
            "settings.changed", f"Living city panorama saved on {len(panels)} displays", app=app
        )

    async def set_app_config(self, target_id: str, app_id: str, raw: dict[str, Any] | None) -> None:
        """Persist a complete config, or resume inheritance; other displays keep their instances."""
        async with self.configuration_lock:
            runtime = self.runtime(target_id)
            target = runtime.target
            app = self._host.engine.registry.get(app_id)
            configs = target.app_configs.copy()
            instances = runtime.instances.copy()
            if raw is None:
                if app_id not in configs:
                    return
                configs.pop(app_id)
                instances.pop(app_id, None)
            else:
                configured = self._host.configured_app(app_id, raw)
                config = configured.plugin.config.model_dump(mode="json")
                if configs.get(app_id) == config and app_id in instances:
                    return
                configs[app_id] = config
                instances[app_id] = self._host.engine.target_instance(target_id, configured)
            updated = target.model_copy(update={"app_configs": configs})
            await self._targets.save(updated)
            self._targets.replace(updated, instances=instances)
            self._host.events.emit(
                "settings.changed",
                f"{target.name}: {app.manifest.name} settings changed",
                app=app_id,
            )

    def show_test_pattern(self, target_id: str, seconds: float, app: str) -> TargetRuntime:
        runtime = self.runtime(target_id)
        until = self._host.clock.now() + timedelta(seconds=seconds)
        self._targets.show_temporarily(runtime, app, until)
        return runtime

    # -- revocation ----------------------------------------------------------------------

    async def revoke(self, target_id: str, why: str = "revoked in PixelHub") -> bool:
        async with self.configuration_lock:
            return await self._revoke(target_id, why)

    async def _revoke(self, target_id: str, why: str) -> bool:
        runtime = self._targets.get(target_id)
        record = self._keys.pop(target_id, None)
        if record is None:
            return False
        self._tokens.pop(record.token_hash, None)
        self._revoked.append(record.token_hash)
        await asyncio.to_thread(self._host.store.delete_token, target_id)
        if (handle := self._sockets.pop(target_id, None)) is not None:
            handle.close(4001)
        if runtime is not None:
            runtime.link = None
            self._host.events.emit("settings.changed", f"Display {runtime.target.name} {why}")
        return True

    async def delete(self, target_id: str) -> bool:
        async with self.configuration_lock:
            return await self._delete(target_id)

    async def _delete(self, target_id: str) -> bool:
        if self._targets.get(target_id) is None:
            return False
        await self._revoke(target_id, "removed")
        await self._targets.remove(target_id)
        return await asyncio.to_thread(self._host.store.delete_target, target_id)

    async def restored(self, targets: list[StoredTarget]) -> None:
        """Apply the new records while the caller still holds ``configuration_lock``."""
        keep = {t.id for t in targets}
        for runtime in self._targets.all():
            if runtime.id not in keep:
                if (record := self._keys.pop(runtime.id, None)) is not None:
                    self._tokens.pop(record.token_hash, None)
                    self._revoked.append(record.token_hash)
                    if (handle := self._sockets.pop(runtime.id, None)) is not None:
                        handle.close(4001)
                await self._targets.remove(runtime.id)
        for target in targets:
            if self._targets.get(target.id) is not None:
                await self._refresh_config(self._targets.replace(target))
            else:
                self._targets.add(target, None)

    def is_paired(self, target_id: str) -> bool:
        return target_id in self._keys

    def token_info(self, target_id: str) -> DeviceToken | None:
        return self._keys.get(target_id)

    # -- push sockets (§6) ---------------------------------------------------------------

    def open_socket(self, runtime: TargetRuntime) -> PushHandle:
        """One socket per device: an older one is closed with 4003 (§6.1)."""
        old = self._sockets.get(runtime.id)
        if old is not None:
            old.close(4003)
        handle = PushHandle()
        self._sockets[runtime.id] = handle
        assert runtime.link is not None  # noqa: S101
        runtime.link.socket_open = True
        return handle

    def close_socket(self, runtime: TargetRuntime, handle: PushHandle) -> None:
        if self._sockets.get(runtime.id) is handle:
            del self._sockets[runtime.id]
            if runtime.link is not None:
                runtime.link.socket_open = False
                runtime.link.socket_closed_at = self._host.clock.now()
        self._contact.set()

    def socket_open(self, target_id: str) -> bool:
        return target_id in self._sockets

    # -- online / offline events (§5.6) --------------------------------------------------

    async def _watch(self) -> None:
        clock = self._host.clock
        while True:
            self._contact.clear()
            now = clock.now()
            deadline: datetime | None = None
            for runtime in self._targets.all():
                link = runtime.link
                if link is None or link.reported_offline or link.last_contact is None:
                    continue
                if link.status(now) == "offline":
                    link.reported_offline = True
                    self._host.events.emit(
                        "display.disconnected", f"Display {runtime.target.name} is offline"
                    )
                    continue
                at = link.offline_at()
                if at is not None:
                    deadline = at if deadline is None else min(deadline, at)
            waits: set[asyncio.Future[object]] = {asyncio.ensure_future(self._contact.wait())}
            if deadline is not None:
                waits.add(asyncio.ensure_future(clock.sleep_until(deadline + timedelta(seconds=1))))
            try:
                await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for waiter in waits:
                    waiter.cancel()


def _default_settings(caps: DisplayCapabilities) -> TargetSettings:
    interval = 300 if caps.technology == "eink" else 60
    return TargetSettings(refresh_interval_s=interval)


def _first_error(exc: ValidationError) -> str:
    error = exc.errors()[0]
    where = ".".join(str(p) for p in error["loc"]) or "document"
    return f"{where}: {error['msg']}"
