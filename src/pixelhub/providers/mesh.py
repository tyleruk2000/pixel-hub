"""A mesh network as heard by one or more gateways: nodes and messages, bounded.

Shared by the Meshtastic and MeshCore sources. ``MeshLog`` keeps a node table
(an LRU of at most ``max_nodes``), a ring of recent text messages and hourly
message counts, and produces immutable ``MeshState`` snapshots.
"""

from __future__ import annotations

from collections import OrderedDict, deque
from dataclasses import dataclass, fields, replace
from datetime import datetime, timedelta
from typing import Any

MAX_NODES = 200
MAX_MESSAGES = 40
HOURS = 24
SEEN_PACKETS = 512


@dataclass(frozen=True, slots=True)
class MeshNode:
    id: str
    first_heard: datetime
    last_heard: datetime
    packets: int = 0
    short_name: str | None = None
    long_name: str | None = None
    role: str | None = None
    hardware: str | None = None
    snr: float | None = None
    rssi: int | None = None
    hops: int | None = None
    battery: int | None = None
    """Percent; above 100 means externally powered (Meshtastic convention)."""
    voltage: float | None = None
    channel_util: float | None = None
    air_util_tx: float | None = None
    uptime_s: int | None = None
    temperature_c: float | None = None
    humidity: float | None = None
    pressure_hpa: float | None = None
    latitude: float | None = None
    longitude: float | None = None
    altitude_m: float | None = None
    position_at: datetime | None = None
    telemetry_at: datetime | None = None
    gateway: str | None = None
    """The gateway (or repeater) that reported it last."""

    @property
    def label(self) -> str:
        return self.short_name or self.long_name or self.id

    @property
    def powered(self) -> bool:
        return self.battery is not None and self.battery > 100  # noqa: PLR2004


@dataclass(frozen=True, slots=True)
class MeshMessage:
    seq: int
    at: datetime
    sender: str
    """Node id."""
    channel: str
    """Channel name (Meshtastic), channel hash or ``DM``."""
    direct: bool
    text: str | None
    """None when it could not be read (encrypted)."""
    to: str | None = None
    hops: int | None = None
    snr: float | None = None


@dataclass(frozen=True, slots=True)
class MeshState:
    nodes: tuple[MeshNode, ...]
    """Most recently heard first."""
    messages: tuple[MeshMessage, ...]
    """Newest first."""
    per_hour: tuple[int, ...]
    """Text messages in each of the last 24 hours, oldest first."""
    packets: int
    gateways: tuple[str, ...] = ()
    """Gateways (or reporting repeaters) heard from."""

    def node(self, node_id: str) -> MeshNode | None:
        return next((n for n in self.nodes if n.id == node_id), None)


EMPTY_MESH = MeshState((), (), (0,) * HOURS, 0)
_NODE_FIELDS = {f.name for f in fields(MeshNode)}


class MeshLog:
    def __init__(self, *, max_nodes: int = MAX_NODES, max_messages: int = MAX_MESSAGES) -> None:
        self._nodes: OrderedDict[str, MeshNode] = OrderedDict()
        self._max = max_nodes
        self._messages: deque[MeshMessage] = deque(maxlen=max_messages)
        self._hours: deque[tuple[int, int]] = deque(maxlen=HOURS)
        self._seen: OrderedDict[object, None] = OrderedDict()
        self._seq = 0
        self._packets = 0
        self._gateways: OrderedDict[str, None] = OrderedDict()

    def duplicate(self, key: object) -> bool:
        """True if this packet was already counted (heard through another gateway)."""
        if key in self._seen:
            return True
        self._seen[key] = None
        while len(self._seen) > SEEN_PACKETS:
            self._seen.popitem(last=False)
        return False

    def packet(self, gateway: str | None) -> None:
        self._packets += 1
        if gateway:
            self._gateways[gateway] = None
            self._gateways.move_to_end(gateway)
            while len(self._gateways) > 8:  # noqa: PLR2004
                self._gateways.popitem(last=False)

    def node(self, node_id: str, at: datetime, **values: Any) -> MeshNode:  # noqa: ANN401
        """Update (or create) a node; ``None`` values leave what is known unchanged."""
        known = {k: v for k, v in values.items() if v is not None and k in _NODE_FIELDS}
        old = self._nodes.get(node_id)
        node = old or MeshNode(node_id, at, at)
        node = replace(node, last_heard=max(at, node.last_heard), packets=node.packets + 1, **known)
        self._nodes[node_id] = node
        self._nodes.move_to_end(node_id)
        while len(self._nodes) > self._max:
            self._nodes.popitem(last=False)
        return node

    def message(
        self,
        at: datetime,
        sender: str,
        channel: str,
        text: str | None,
        *,
        direct: bool,
        to: str | None = None,
        hops: int | None = None,
        snr: float | None = None,
    ) -> None:
        self._seq += 1
        self._messages.appendleft(
            MeshMessage(self._seq, at, sender, channel, direct, text, to, hops, snr)
        )
        hour = int(at.timestamp() // 3600)
        if self._hours and self._hours[-1][0] == hour:
            self._hours[-1] = (hour, self._hours[-1][1] + 1)
        else:
            self._hours.append((hour, 1))

    def state(self, now: datetime) -> MeshState:
        current = int(now.timestamp() // 3600)
        counts = dict(self._hours)
        return MeshState(
            nodes=tuple(reversed(self._nodes.values())),
            messages=tuple(self._messages),
            per_hour=tuple(counts.get(h, 0) for h in range(current - HOURS + 1, current + 1)),
            packets=self._packets,
            gateways=tuple(reversed(self._gateways)),
        )


def online(state: MeshState, now: datetime, minutes: int) -> int:
    cutoff = now - timedelta(minutes=minutes)
    return sum(1 for n in state.nodes if n.last_heard >= cutoff)
