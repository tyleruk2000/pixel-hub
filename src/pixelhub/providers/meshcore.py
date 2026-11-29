"""MeshCore (experimental): packets a repeater hears, via ``meshcoretomqtt`` on your broker.

MeshCore has no stable read-only feed of decoded mesh traffic yet (docs/radio.md).
What can be verified today:

* ``meshcoretomqtt`` (Cisien/meshcoretomqtt, MIT) runs beside a repeater built
  with packet logging and publishes each logged packet as JSON to
  ``meshcore/{IATA}/{PUBLIC_KEY}/packets``: ``type`` ``"PACKET"``, ``direction``
  ``rx``/``tx``, ``packet_type``, ``route`` (``F``/``D``), ``SNR``, ``RSSI``,
  ``hash``, ``origin`` (the reporting repeater's name), ``origin_id`` and
  ``raw``: the radio bytes as hex (the firmware's ``logRxRaw``).
* The packet format (MeshCore ``docs/packet_format.md``, ``docs/payloads.md``,
  MIT, firmware v1.12+): header ``0bVVPPPPRR`` (route type, payload type,
  version), 4 transport-code bytes for the TRANSPORT routes, ``path_length``
  (hop count in bits 0-5, hash size - 1 in bits 6-7), the path, the payload.
  Integers are little-endian. A node advert (payload type 4) is public key (32),
  timestamp (4), signature (64) and app data: flags (low nibble: 1 chat,
  2 repeater, 3 room server, 4 sensor; 0x10 location, 0x20/0x40 two reserved
  16-bit features, 0x80 name), latitude and longitude as int32 x 1e6, the name.

PixelHub decodes adverts (names, kinds, positions, hops) and counts messages.
Message contents are encrypted (channel or per-contact keys) and are not read.
Signatures are not checked, so a forged advert would be shown as heard.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from pixelhub.providers.geo import destination
from pixelhub.providers.mesh import MeshState
from pixelhub.providers.mqtt_stream import MeshMqttFeed

if TYPE_CHECKING:
    from pydantic import JsonValue

ATTRIBUTION = "MeshCore packets via meshcoretomqtt on your MQTT broker (experimental)"
ATTRIBUTION_URL = "https://github.com/Cisien/meshcoretomqtt"
ROUTES = ("TRANSPORT_FLOOD", "FLOOD", "DIRECT", "TRANSPORT_DIRECT")
PAYLOADS = (
    "REQ",
    "RESPONSE",
    "TXT_MSG",
    "ACK",
    "ADVERT",
    "GRP_TXT",
    "GRP_DATA",
    "ANON_REQ",
    "PATH",
    "TRACE",
    "MULTIPART",
    "CONTROL",
    "RESERVED_C",
    "RESERVED_D",
    "RESERVED_E",
    "RAW_CUSTOM",
)
NODE_KINDS = {1: "CHAT", 2: "REPEATER", 3: "ROOM", 4: "SENSOR"}
ADVERT = 4
TXT_MSG = 2
GRP_TXT = 5
MAX_RAW = 255
ADV_LOCATION = 0x10
ADV_FEATURE1 = 0x20
ADV_FEATURE2 = 0x40
ADV_NAME = 0x80
_ADVERT_FIXED = 32 + 4 + 64


@dataclass(frozen=True, slots=True)
class RawPacket:
    route: str
    payload_type: int
    version: int
    hops: int
    path: bytes
    payload: bytes

    @property
    def kind(self) -> str:
        return PAYLOADS[self.payload_type]


@dataclass(frozen=True, slots=True)
class Advert:
    public_key: bytes
    timestamp: int
    kind: str | None
    latitude: float | None
    longitude: float | None
    name: str | None

    @property
    def node_id(self) -> str:
        return self.public_key[:6].hex()


def decode_packet(raw: bytes) -> RawPacket:
    """One on-air MeshCore packet (format version 1). ``ValueError`` if malformed."""
    if not 2 <= len(raw) <= MAX_RAW:  # noqa: PLR2004
        raise ValueError("packet length out of range")
    header = raw[0]
    route = header & 0x03
    payload_type = (header >> 2) & 0x0F
    version = header >> 6
    offset = 1
    if route in (0, 3):
        offset += 4  # transport codes
    if offset >= len(raw):
        raise ValueError("truncated before path length")
    path_len = raw[offset]
    offset += 1
    hops = path_len & 0x3F
    hash_size = (path_len >> 6) + 1
    if hash_size == 4:  # noqa: PLR2004 - reserved
        raise ValueError("reserved path hash size")
    end = offset + hops * hash_size
    if end > len(raw) or hops * hash_size > 64:  # noqa: PLR2004 - MAX_PATH_SIZE
        raise ValueError("bad path")
    return RawPacket(ROUTES[route], payload_type, version, hops, raw[offset:end], raw[end:])


def decode_advert(payload: bytes) -> Advert:
    if len(payload) < _ADVERT_FIXED + 1:
        raise ValueError("short advert")
    key = payload[:32]
    (timestamp,) = struct.unpack_from("<I", payload, 32)
    data = payload[_ADVERT_FIXED:]
    flags = data[0]
    i = 1
    lat = lon = None
    if flags & ADV_LOCATION:
        if len(data) < i + 8:
            raise ValueError("short advert location")
        lat_i, lon_i = struct.unpack_from("<ii", data, i)
        i += 8
        if (lat_i, lon_i) != (0, 0) and abs(lat_i) <= 90_000_000 and abs(lon_i) <= 180_000_000:  # noqa: PLR2004
            lat, lon = lat_i / 1e6, lon_i / 1e6
    if flags & ADV_FEATURE1:
        i += 2
    if flags & ADV_FEATURE2:
        i += 2
    name = None
    if flags & ADV_NAME and i < len(data):
        name = data[i:].split(b"\0", 1)[0].decode("utf-8", errors="replace").strip()[:32] or None
    return Advert(key, timestamp, NODE_KINDS.get(flags & 0x0F), lat, lon, name)


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, str):
        try:
            number = float(value)
        except ValueError:
            return None
        return number if math.isfinite(number) else None
    return None


def topic_filters(root: str, iata: str | None) -> tuple[str, ...]:
    return (f"{root.strip('/')}/{iata or '+'}/+/packets",)


class MeshCoreMqtt(MeshMqttFeed):
    id = "meshcore-mqtt"
    source = "mqtt"

    def handle(self, topic: str, value: JsonValue, at: datetime) -> bool:
        del topic
        if not isinstance(value, dict):
            return False
        return self.report(value, at)

    def report(self, report: dict[str, Any], at: datetime) -> bool:
        if report.get("type") != "PACKET" or report.get("direction") != "rx":
            return False
        raw_hex = report.get("raw")
        if not isinstance(raw_hex, str) or len(raw_hex) > MAX_RAW * 2:
            return False
        packet = decode_packet(bytes.fromhex(raw_hex))
        key = report.get("hash") if isinstance(report.get("hash"), str) else raw_hex
        if self.log.duplicate(key):
            return False
        origin = report.get("origin")
        reporter = origin.strip()[:24] if isinstance(origin, str) and origin.strip() else None
        self.log.packet(reporter)
        snr, rssi = _number(report.get("SNR")), _number(report.get("RSSI"))
        direct = packet.hops == 0
        radio = {
            "snr": snr if direct else None,
            "rssi": None if rssi is None or not direct else int(rssi),
            "hops": packet.hops,
            "gateway": reporter,
        }
        if packet.payload_type == ADVERT:
            advert = decode_advert(packet.payload)
            self.log.node(
                advert.node_id,
                at,
                long_name=advert.name,
                role=advert.kind,
                latitude=advert.latitude,
                longitude=advert.longitude,
                position_at=at if advert.latitude is not None else None,
                **radio,
            )
        elif packet.payload_type == GRP_TXT and packet.payload:
            channel = f"#{packet.payload[0]:02X}"
            self.log.message(at, "GROUP", channel, None, direct=False, hops=packet.hops, snr=snr)
        elif packet.payload_type == TXT_MSG and len(packet.payload) >= 2:  # noqa: PLR2004
            sender = f"#{packet.payload[1]:02X}"
            self.log.message(at, sender, "DM", None, direct=True, hops=packet.hops, snr=snr)
        return True

    def simulated(self) -> SimulatedMeshCore:
        return SimulatedMeshCore(self.latitude, self.longitude)


# -- simulation and test vectors ----------------------------------------------------------


def encode_advert_packet(
    key_byte: int,
    *,
    name: str,
    kind: int,
    position: tuple[float, float] | None,
    hops: int = 0,
    timestamp: int = 1_790_000_000,
) -> bytes:
    """A flood-routed advert laid out exactly as docs/payloads.md describes (no valid
    signature: PixelHub does not check signatures)."""
    flags = kind | ADV_NAME | (ADV_LOCATION if position else 0)
    app = bytes([flags])
    if position:
        app += struct.pack("<ii", round(position[0] * 1e6), round(position[1] * 1e6))
    app += name.encode()
    payload = bytes([key_byte] * 32) + struct.pack("<I", timestamp) + bytes(64) + app
    header = (ADVERT << 2) | 0x01  # flood
    path = bytes(range(0x10, 0x10 + hops))
    return bytes([header, hops]) + path + payload


def encode_group_text(channel_hash: int, *, hops: int = 1) -> bytes:
    header = (GRP_TXT << 2) | 0x01
    return bytes([header, hops, *range(0x20, 0x20 + hops), channel_hash, 0xAB, 0xCD]) + bytes(16)


_SIM: tuple[tuple[int, str, int, float, float, int], ...] = (
    # key byte, name, kind, bearing, km, hops
    (0x11, "Sim Hilltop RPT", 2, 40.0, 16.0, 0),
    (0x22, "Sim Club Room", 3, 160.0, 7.5, 0),
    (0x33, "SimAlice", 1, 260.0, 3.2, 1),
    (0x44, "SimBob", 1, 320.0, 22.0, 2),
    (0x55, "Sim Tower RPT", 2, 95.0, 41.0, 1),
    (0x66, "Sim Weather", 4, 200.0, 11.0, 1),
)


class SimulatedMeshCore:
    def __init__(self, latitude: float | None, longitude: float | None) -> None:
        self.latitude = 51.5 if latitude is None else latitude
        self.longitude = -0.12 if longitude is None else longitude

    def sample(self, now: datetime) -> MeshState:
        feed = MeshCoreMqtt(None, ())
        t = now.timestamp()
        events: list[tuple[float, dict[str, Any]]] = []
        for i, (key, name, kind, bearing, km, hops) in enumerate(_SIM):
            heard = t - ((t + i * 71) % 1800)
            position = destination(self.latitude, self.longitude, bearing, km)
            raw = encode_advert_packet(key, name=name, kind=kind, position=position, hops=hops)
            events.append((heard, _report(raw, snr=8.0 - km / 5, rssi=-70 - km)))
        for k in range(5):
            sent = float(math.floor(t / 600) * 600 - 60 - k * 1300)
            raw = encode_group_text(0x11 if k % 2 else 0x8B, hops=k % 3)
            events.append((sent, _report(raw, snr=5.0, rssi=-95, hash_=f"SIM{k}")))
        for at, report in sorted(events, key=lambda e: e[0]):
            if at <= t:
                feed.report(report, datetime.fromtimestamp(at, UTC))
        return feed.log.state(now)


def _report(raw: bytes, *, snr: float, rssi: float, hash_: str | None = None) -> dict[str, Any]:
    return {
        "origin": "Sim Hilltop RPT",
        "origin_id": "11" * 32,
        "type": "PACKET",
        "direction": "rx",
        "packet_type": str((raw[0] >> 2) & 0x0F),
        "route": "F",
        "raw": raw.hex().upper(),
        "SNR": str(round(snr)),
        "RSSI": str(round(rssi)),
        "hash": hash_ or raw[:8].hex().upper(),
    }
