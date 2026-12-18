"""One paired device's protocol state: frame numbering, refresh hints, contact and telemetry.

Memory only (a restart forgets it; devices simply check in again), bounded
everywhere. Knows nothing about apps or HTTP.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Literal

from PIL import ImageChops

from pixelhub.devices.encode import encode_region, frame_etag
from pixelhub.devices.ratelimit import RateLimiter

if TYPE_CHECKING:
    from collections.abc import Callable

    from PIL import Image

    from pixelhub.devices.capabilities import Compression, PixelFormat
    from pixelhub.devices.protocol import Command, StatusReport

LinkStatus = Literal["online", "sleeping", "offline"]

ONLINE_WINDOW = timedelta(seconds=60)
"""§5.6: a pull device is online within 60 s of contact; a push device offline 60 s after
its socket closed."""
MIN_GRACE = timedelta(seconds=30)
STATUS_HISTORY = 20
LOG_LINES = 50
MAX_COMMANDS = 8
COMMAND_TTL = timedelta(hours=24)
FULL_REFRESH_EVERY = 20
U32_MAX = 4294967295

# §12.2 per-device limits (events per minute, burst = the minute's worth).
LIMITS = {"capabilities": 6, "config": 12, "frame": 60, "status": 6, "ws": 6}
INPUT_MESSAGES_PER_S = 10
INPUT_EVENTS_PER_S = 50


@dataclass(frozen=True, slots=True)
class PulledFrame:
    """A frame as encoded for ``GET frame``: one per change of the device's pixels."""

    frame_id: int
    etag: str
    format: PixelFormat
    compression: Compression
    width: int
    height: int
    payload: bytes
    data: bytes
    rendered_at: datetime
    full_refresh: bool
    source: object
    """The rendered frame this was encoded from (identity: re-encode only on change)."""


@dataclass(frozen=True, slots=True)
class StatusEntry:
    at: datetime
    report: StatusReport


@dataclass(slots=True)
class _PendingCommand:
    command: Command
    created: datetime


@dataclass(slots=True)
class DeviceLink:
    target_id: str
    monotonic: Callable[[], float]
    frame_id: int = 0
    """Last frame id issued; increases by one per new frame, 4294967295 wraps to 1."""
    served_frame_id: int = 0
    """The frame id the last ``GET frame`` answered with."""
    last_contact: datetime | None = None
    address: str | None = None
    expected_next: datetime | None = None
    interval: timedelta = timedelta(minutes=5)
    """Pull: the Next-Poll last sent (sets the sleeping/offline windows)."""
    socket_open: bool = False
    socket_closed_at: datetime | None = None
    pulled: PulledFrame | None = None
    frames_since_full: int = 0
    full_refresh_due: bool = True
    """§5.2: the first frame after pairing is a full refresh."""
    resend_full: bool = False
    """A ``refresh`` action: the next ``GET frame`` answers 200 with a full refresh, even
    if the device already shows the frame."""
    expect_change: bool = False
    """Input was applied: if the next pulled frame has not changed yet, ask the device to
    look again soon (§9.1)."""
    statuses: deque[StatusEntry] = field(default_factory=lambda: deque(maxlen=STATUS_HISTORY))
    log: deque[str] = field(default_factory=lambda: deque(maxlen=LOG_LINES))
    commands: dict[str, _PendingCommand] = field(default_factory=dict)
    frames_sent: int = 0
    bytes_sent: int = 0
    last_frame_at: datetime | None = None
    reported_offline: bool = False
    previous_image: Image.Image | None = None
    """The last pulled frame's native pixels (for the more-than-half-changed rule)."""
    limits: dict[str, RateLimiter] = field(init=False)

    def __post_init__(self) -> None:
        self.limits = {
            name: RateLimiter(per_minute, 60, per_minute, self.monotonic, max_keys=1)
            for name, per_minute in LIMITS.items()
        }
        self.limits["input_messages"] = RateLimiter(
            INPUT_MESSAGES_PER_S, 1, 2 * INPUT_MESSAGES_PER_S, self.monotonic, max_keys=1
        )
        self.limits["input_events"] = RateLimiter(
            INPUT_EVENTS_PER_S, 1, 2 * INPUT_EVENTS_PER_S, self.monotonic, max_keys=1
        )

    def limited(self, name: str, cost: float = 1.0) -> float | None:
        """Seconds to wait if the ``name`` limit is exceeded (else None, and it is spent)."""
        return self.limits[name].take("device", cost)

    # -- contact and status (§5.6) -----------------------------------------------------

    def contact(self, now: datetime, address: str | None) -> bool:
        """Record any authenticated request or message; True if the device was offline."""
        self.last_contact = now
        if address:
            self.address = address
        was_offline, self.reported_offline = self.reported_offline, False
        return was_offline

    def note(self, now: datetime, message: str) -> None:
        self.log.append(f"{now.isoformat(timespec='seconds')} {message[:200]}")

    def _grace(self) -> timedelta:
        return max(MIN_GRACE, self.interval * 0.1)

    def status(self, now: datetime) -> LinkStatus:
        if self.socket_open:
            return "online"
        if self.last_contact is not None and now - self.last_contact <= ONLINE_WINDOW:
            return "online"
        if self.expected_next is not None:
            if now <= self.expected_next + self._grace():
                return "sleeping"
            offline_at = self.offline_at()
            if offline_at is not None and now <= offline_at:
                return "sleeping"  # one or two missed check-ins: probably a slow wake
        if self.socket_closed_at is not None and now - self.socket_closed_at <= ONLINE_WINDOW:
            return "online"
        return "offline"

    def offline_at(self) -> datetime | None:
        """When the device counts as offline if nothing is heard (§5.6); None if never seen."""
        candidates = []
        if self.expected_next is not None:
            candidates.append(self.expected_next + 2 * self.interval + self._grace())
        if self.socket_closed_at is not None:
            candidates.append(self.socket_closed_at + ONLINE_WINDOW)
        if self.last_contact is not None:
            candidates.append(self.last_contact + ONLINE_WINDOW)
        return max(candidates) if candidates else None

    # -- pull frames (§5) --------------------------------------------------------------

    def next_frame_id(self) -> int:
        self.frame_id = self.frame_id % U32_MAX + 1
        return self.frame_id

    def pull_frame(
        self,
        source: object,
        image_of: Callable[[], Image.Image],
        *,
        rendered_at: datetime,
        fmt: PixelFormat,
        compression: Compression,
        window_bits: int,
        eink: bool,
    ) -> PulledFrame:
        """The device's current frame; encodes ``image_of()`` (native) only for a new source."""
        old = self.pulled
        if (
            old is not None
            and old.source is source
            and (old.format, old.compression) == (fmt, compression)
        ):
            return old
        image = image_of()
        region = encode_region(
            image, (0, 0, image.width, image.height), fmt, compression, window_bits
        )
        etag = frame_etag(fmt, image.width, image.height, region.payload)
        if old is not None and old.etag == etag:
            frame = PulledFrame(
                old.frame_id, etag, fmt, region.compression, image.width, image.height,
                region.payload, region.data, old.rendered_at, old.full_refresh, source,
            )  # fmt: skip
            self.pulled = frame
            return frame
        full = eink and self._full_refresh(old, image)
        frame = PulledFrame(
            self.next_frame_id(), etag, fmt, region.compression, image.width, image.height,
            region.payload, region.data, rendered_at, full, source,
        )  # fmt: skip
        self.pulled = frame
        self.previous_image = image
        return frame

    def _full_refresh(self, old: PulledFrame | None, image: Image.Image) -> bool:
        """§5.2: first frame, every ``FULL_REFRESH_EVERY`` frames, over half the pixels
        changed, or a ``refresh`` action."""
        previous = self.previous_image
        due = self.full_refresh_due or old is None or previous is None
        due = due or self.frames_since_full + 1 >= FULL_REFRESH_EVERY
        if not due and previous is not None and previous.size == image.size:
            diff = ImageChops.difference(previous, image).convert("L")
            changed = image.width * image.height - diff.histogram()[0]
            due = changed * 2 > image.width * image.height
        if due:
            self.full_refresh_due = False
            self.frames_since_full = 0
        else:
            self.frames_since_full += 1
        return due

    def schedule_next(self, now: datetime, seconds: int) -> None:
        self.expected_next = now + timedelta(seconds=seconds)
        self.interval = timedelta(seconds=seconds)

    # -- telemetry ---------------------------------------------------------------------

    def record_status(self, now: datetime, report: StatusReport) -> bool:
        """Keep the report; True if it completed pending commands (the config changes)."""
        self.statuses.append(StatusEntry(now, report))
        done = [d.id for d in report.commands_done if self.commands.pop(d.id, None) is not None]
        for command_id in done:
            self.note(now, f"command {command_id} done")
        for error in report.errors:
            self.note(now, f"device error {error.code}: {error.message}")
        return bool(done)

    @property
    def latest_status(self) -> StatusReport | None:
        return self.statuses[-1].report if self.statuses else None

    # -- commands (§10) ----------------------------------------------------------------

    def add_command(self, now: datetime, command: Command) -> None:
        self.expire_commands(now)
        while len(self.commands) >= MAX_COMMANDS:
            del self.commands[next(iter(self.commands))]
        self.commands[command.id] = _PendingCommand(command, now)

    def expire_commands(self, now: datetime) -> None:
        for command_id in [c for c, p in self.commands.items() if now - p.created > COMMAND_TTL]:
            del self.commands[command_id]

    def pending_commands(self, now: datetime) -> list[Command]:
        self.expire_commands(now)
        return [p.command for p in self.commands.values()]

    def command_done(self, command_id: str) -> None:
        self.commands.pop(command_id, None)


def clamp_next_poll(seconds: float, min_refresh_s: float, poll_interval_s: int) -> int:
    """§5.3: clamp the server's wish into ``[max(1, min_refresh), poll_interval]``."""
    floor = max(1, math.ceil(min_refresh_s))
    return max(floor, min(poll_interval_s, math.ceil(seconds)))
