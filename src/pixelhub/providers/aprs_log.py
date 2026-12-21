"""The receive-side APRS picture: stations heard, messages and activity, bounded.

``AprsLog`` folds parsed packets into a station table (an LRU of at most
``max_stations``) and a ring of recent messages, and produces immutable
``AprsState`` snapshots for apps. It is shared by the APRS-IS and KISS sources
and by the simulation, so every source looks the same to the app.
"""

from __future__ import annotations

from collections import OrderedDict, deque
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from pixelhub.providers.aprs_packet import Message, Packet, Position, path_summary
from pixelhub.providers.aprs_weather import Weather

MAX_STATIONS = 300
MAX_MESSAGES = 60
ACTIVITY_MINUTES = 60


@dataclass(frozen=True, slots=True)
class Station:
    callsign: str
    """Callsign-SSID, or the object/item name."""
    first_heard: datetime
    last_heard: datetime
    packets: int
    position: Position | None = None
    position_at: datetime | None = None
    comment: str = ""
    status: str | None = None
    weather: Weather | None = None
    weather_at: datetime | None = None
    digis: tuple[str, ...] = ()
    """Digipeaters that relayed the last packet."""
    igate: str | None = None
    q: str | None = None
    sender: str | None = None
    """For objects and items: the station that sent them."""
    mice_message: str | None = None
    killed: bool = False

    @property
    def symbol(self) -> tuple[str, str] | None:
        return (self.position.symbol_table, self.position.symbol) if self.position else None


@dataclass(frozen=True, slots=True)
class HeardMessage:
    seq: int
    """Increases by one per message kept, so apps can spot new ones."""
    at: datetime
    source: str
    addressee: str
    text: str
    number: str | None
    kind: str


@dataclass(frozen=True, slots=True)
class AprsState:
    stations: tuple[Station, ...]
    """Most recently heard first."""
    messages: tuple[HeardMessage, ...]
    """Newest first."""
    packets: int
    """Packets received since the source started."""
    per_minute: tuple[int, ...]
    """Packets in each of the last ``ACTIVITY_MINUTES`` minutes, oldest first."""
    server: str | None = None
    """The APRS-IS server that answered the login, or the TNC address."""
    verified: bool | None = None

    def station(self, callsign: str) -> Station | None:
        upper = callsign.upper()
        return next((s for s in self.stations if s.callsign.upper() == upper), None)


EMPTY_STATE = AprsState((), (), 0, ())


class AprsLog:
    def __init__(
        self, *, max_stations: int = MAX_STATIONS, max_messages: int = MAX_MESSAGES
    ) -> None:
        self._stations: OrderedDict[str, Station] = OrderedDict()
        self._max = max_stations
        self._messages: deque[HeardMessage] = deque(maxlen=max_messages)
        self._seq = 0
        self._packets = 0
        self._minutes: deque[tuple[int, int]] = deque(maxlen=ACTIVITY_MINUTES)
        self._dedupe: OrderedDict[tuple[str, str, str | None], datetime] = OrderedDict()
        self.server: str | None = None
        self.verified: bool | None = None

    def add(self, packet: Packet, at: datetime) -> None:
        self._packets += 1
        minute = int(at.timestamp() // 60)
        if self._minutes and self._minutes[-1][0] == minute:
            self._minutes[-1] = (minute, self._minutes[-1][1] + 1)
        else:
            self._minutes.append((minute, 1))
        if packet.kind == "message" and packet.message is not None:
            self._message(packet, packet.message, at)
            self._touch(packet, at, track_position=False)
            return
        if packet.kind in ("telemetry", "other"):
            self._touch(packet, at, track_position=False)
            return
        self._touch(packet, at, track_position=True)

    def _message(self, packet: Packet, message: Message, at: datetime) -> None:
        if message.kind in ("ack", "rej"):
            return
        key = (packet.source, message.addressee, message.number or message.text)
        seen = self._dedupe.get(key)
        if seen is not None and at - seen < timedelta(minutes=30):
            return  # retries of the same numbered message (APRS resends until acked)
        self._dedupe[key] = at
        self._dedupe.move_to_end(key)
        while len(self._dedupe) > MAX_MESSAGES * 4:
            self._dedupe.popitem(last=False)
        self._seq += 1
        self._messages.appendleft(
            HeardMessage(
                self._seq,
                at,
                packet.source,
                message.addressee,
                message.text,
                message.number,
                message.kind,
            )
        )

    def _touch(self, packet: Packet, at: datetime, *, track_position: bool) -> None:
        key = packet.subject.upper()
        old = self._stations.get(key)
        digis, igate, q = path_summary(packet.path)
        station = old or Station(packet.subject, at, at, 0)
        station = replace(
            station,
            last_heard=at,
            packets=station.packets + 1,
            digis=digis,
            igate=igate,
            q=q,
            sender=packet.source if packet.name else None,
        )
        if track_position and packet.position is not None:
            station = replace(station, position=packet.position, position_at=at)
        if packet.comment and packet.kind != "weather":
            station = replace(station, comment=packet.comment)
        if packet.status is not None:
            station = replace(station, status=packet.status)
        if packet.weather is not None and not packet.weather.empty:
            station = replace(station, weather=packet.weather, weather_at=at)
        if packet.mice_message is not None:
            station = replace(station, mice_message=packet.mice_message)
        if packet.name:
            station = replace(station, killed=packet.killed)
        self._stations[key] = station
        self._stations.move_to_end(key)
        while len(self._stations) > self._max:
            self._stations.popitem(last=False)

    def state(self, now: datetime) -> AprsState:
        current = int(now.timestamp() // 60)
        counts = dict(self._minutes)
        per_minute = tuple(
            counts.get(m, 0) for m in range(current - ACTIVITY_MINUTES + 1, current + 1)
        )
        return AprsState(
            stations=tuple(reversed(self._stations.values())),
            messages=tuple(self._messages),
            packets=self._packets,
            per_minute=per_minute,
            server=self.server,
            verified=self.verified,
        )
