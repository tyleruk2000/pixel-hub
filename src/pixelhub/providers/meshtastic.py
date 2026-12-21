"""Meshtastic through the owner's MQTT broker: the gateway's JSON uplink, read-only.

Verified 2026-11-29 against the firmware source (meshtastic/firmware
``src/mqtt/MQTT.cpp`` and ``src/serialization/MeshPacketSerializer.cpp``) and
meshtastic.org's MQTT page:

* A gateway with *JSON output* enabled publishes every packet it uplinks to
  ``<root>/2/json/<channel name>/<gateway id>`` (``root`` defaults to ``msh``;
  the apps set ``msh/<REGION>``); direct messages with PKI go to ``…/json/PKI/…``.
  JSON is not built for nRF52 boards unless built with ``NRF52_USE_JSON``.
* The envelope: ``id``, ``timestamp`` (rx time), ``from``/``to`` (unsigned node
  numbers; firmware before 2.2.0 signed them), ``channel`` (index), ``type``,
  ``sender`` (the gateway id), optional ``rssi``, ``snr``, ``hops_away``,
  ``hop_start`` and ``payload``.
* Payloads by ``type``: ``text`` → ``{"text"}`` (or the text itself if it is
  JSON); ``nodeinfo`` → ``id``, ``longname``, ``shortname``, ``hardware``,
  ``role``; ``position`` → ``latitude_i``/``longitude_i`` (1e-7 degrees),
  ``altitude``…; ``telemetry`` → device metrics (``battery_level`` 0-100, above
  100 means powered; ``voltage``, ``channel_utilization``, ``air_util_tx``,
  ``uptime_seconds``) or environment metrics (``temperature``,
  ``relative_humidity``, ``barometric_pressure`` hPa, …).

The encrypted protobuf topic (``…/2/e/…``) is not read: see docs/radio.md.
Nothing is ever published (no downlink).
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from pixelhub.providers.geo import destination
from pixelhub.providers.mesh import MeshState
from pixelhub.providers.mqtt_stream import MeshMqttFeed

if TYPE_CHECKING:
    from pydantic import JsonValue

ATTRIBUTION = "Meshtastic mesh via your MQTT broker (gateway JSON uplink)"
ATTRIBUTION_URL = "https://meshtastic.org/docs/software/integrations/mqtt/"
BROADCAST = 0xFFFFFFFF
ROLES = (
    "CLIENT",
    "CLIENT_MUTE",
    "ROUTER",
    "ROUTER_CLIENT",
    "REPEATER",
    "TRACKER",
    "SENSOR",
    "TAK",
    "CLIENT_HIDDEN",
    "LOST_AND_FOUND",
    "TAK_TRACKER",
    "ROUTER_LATE",
    "CLIENT_BASE",
)
"""``Config.DeviceConfig.Role`` (meshtastic/protobufs ``config.proto``)."""
MAX_TEXT = 240


def node_id(number: int) -> str:
    return f"!{number & 0xFFFFFFFF:08x}"


def topic_filters(root: str, channels: tuple[str, ...]) -> tuple[str, ...]:
    root = root.strip("/")
    if not channels:
        return (f"{root}/2/json/+/+",)
    return tuple(f"{root}/2/json/{c}/+" for c in channels)


def _num(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _int(value: object) -> int | None:
    n = _num(value)
    return None if n is None else int(n)


def _text(value: object, limit: int = 40) -> str | None:
    return value.strip()[:limit] or None if isinstance(value, str) else None


class MeshtasticMqtt(MeshMqttFeed):
    id = "meshtastic-mqtt"
    source = "mqtt"

    def handle(self, topic: str, value: JsonValue, at: datetime) -> bool:
        parts = topic.split("/")
        if len(parts) < 4 or parts[-4:-2] != ["2", "json"] or not isinstance(value, dict):  # noqa: PLR2004
            return False
        channel, gateway_topic = parts[-2], parts[-1]
        return self.envelope(value, channel, gateway_topic, at)

    def envelope(self, env: dict[str, Any], channel: str, gateway: str, at: datetime) -> bool:
        sender_num = _int(env.get("from"))
        if sender_num is None:
            return False
        sender = node_id(sender_num)
        packet_id = _int(env.get("id"))
        if packet_id and self.log.duplicate((sender_num & 0xFFFFFFFF, packet_id)):
            return False
        gateway_id = _text(env.get("sender")) or gateway
        self.log.packet(gateway_id)
        hops = _int(env.get("hops_away"))
        direct_rf = hops == 0
        common: dict[str, Any] = {
            "hops": hops,
            "gateway": gateway_id,
            # SNR/RSSI describe the last hop into the gateway: only the node's own when direct.
            "snr": _num(env.get("snr")) if direct_rf else None,
            "rssi": _int(env.get("rssi")) if direct_rf else None,
        }
        kind = env.get("type")
        payload = env.get("payload")
        data = payload if isinstance(payload, dict) else {}
        if kind == "nodeinfo":
            role = _int(data.get("role"))
            common |= {
                "short_name": _text(data.get("shortname"), 8),
                "long_name": _text(data.get("longname")),
                "role": ROLES[role] if role is not None and 0 <= role < len(ROLES) else None,
            }
        elif kind == "position":
            lat, lon = _int(data.get("latitude_i")), _int(data.get("longitude_i"))
            if lat and lon and abs(lat) <= 900_000_000 and abs(lon) <= 1_800_000_000:  # noqa: PLR2004
                common |= {
                    "latitude": lat * 1e-7,
                    "longitude": lon * 1e-7,
                    "altitude_m": _num(data.get("altitude")),
                    "position_at": at,
                }
        elif kind == "telemetry":
            common |= _telemetry(data, at)
        elif kind == "text":
            text = data.get("text") if "text" in data else None
            if not isinstance(text, str):
                text = json.dumps(payload)[:MAX_TEXT] if payload is not None else None
            to = _int(env.get("to"))
            to_all = to is None or to in (BROADCAST, -1)
            self.log.message(
                at,
                sender,
                "DM" if channel == "PKI" or not to_all else channel,
                text[:MAX_TEXT] if text else None,
                direct=not to_all,
                to=None if to_all or to is None else node_id(to),
                hops=hops,
                snr=common["snr"],
            )
        self.log.node(sender, at, **common)
        return True

    def simulated(self) -> SimulatedMesh:
        return SimulatedMesh(self.latitude, self.longitude)


def _telemetry(data: dict[str, Any], at: datetime) -> dict[str, Any]:
    out: dict[str, Any] = {"telemetry_at": at}
    if "channel_utilization" in data or "battery_level" in data:
        out |= {
            "battery": _int(data.get("battery_level")),
            "voltage": _num(data.get("voltage")),
            "channel_util": _num(data.get("channel_utilization")),
            "air_util_tx": _num(data.get("air_util_tx")),
            "uptime_s": _int(data.get("uptime_seconds")),
        }
    if "temperature" in data or "relative_humidity" in data or "barometric_pressure" in data:
        out |= {
            "temperature_c": _num(data.get("temperature")),
            "humidity": _num(data.get("relative_humidity")),
            "pressure_hpa": _num(data.get("barometric_pressure")) or None,
        }
    return out


# -- simulation ---------------------------------------------------------------------------

_SIM_NODES: tuple[tuple[int, str, str, int, float, float, int, int], ...] = (
    # number, short, long, role, bearing, km, hops, battery
    (0xA1B2C3D4, "HOME", "Sim home base", 12, 0.0, 0.2, 0, 101),
    (0x1F2E3D4C, "HILL", "Sim hilltop router", 2, 65.0, 14.0, 0, 88),
    (0x5A6B7C8D, "BIKE", "Sim bicycle", 5, 200.0, 4.5, 1, 54),
    (0x0BADCAFE, "WX01", "Sim garden sensor", 6, 120.0, 2.1, 0, 17),
    (0x7E57AB1E, "VAN", "Sim camper van", 0, 300.0, 27.0, 2, 76),
    (0x3C3C3C3C, "TWR", "Sim water tower", 2, 20.0, 38.5, 1, 101),
    (0x42424242, "ALEX", "Sim handheld", 0, 250.0, 9.0, 1, 63),
)
_SIM_TEXTS = (
    ("HILL", "LongFast", "Router check: all good up here"),
    ("ALEX", "LongFast", "Anyone near the station?"),
    ("VAN", "LongFast", "Parked up for the night, 3 hops out"),
    ("BIKE", "DM", "On my way home"),
)


class SimulatedMesh:
    """A small deterministic mesh around home, fed through the real JSON handler."""

    def __init__(self, latitude: float | None, longitude: float | None) -> None:
        self.latitude = 51.5 if latitude is None else latitude
        self.longitude = -0.12 if longitude is None else longitude

    def sample(self, now: datetime) -> MeshState:
        feed = MeshtasticMqtt(None, (), latitude=self.latitude, longitude=self.longitude)
        t = now.timestamp()
        events: list[tuple[float, dict[str, Any], str]] = []
        names = {short: num for num, short, *_ in _SIM_NODES}
        for i, (num, short, long_name, role, bearing, km, hops, battery) in enumerate(_SIM_NODES):
            heard = t - ((t + i * 53) % 900)
            if short == "VAN":
                heard -= 1500  # an older node, heard 25+ min ago
            lat, lon = destination(self.latitude, self.longitude, bearing, km)
            base = {"from": num, "to": BROADCAST, "hops_away": hops, "sender": "!a1b2c3d4"}
            radio = {"snr": round(9.5 - km / 4, 2), "rssi": -60 - int(km * 2)}
            events.append(
                (
                    heard - 120,
                    {
                        **base,
                        **radio,
                        "id": i * 10 + 1,
                        "type": "nodeinfo",
                        "payload": {
                            "id": node_id(num),
                            "shortname": short,
                            "longname": long_name,
                            "hardware": 43,
                            "role": role,
                        },
                    },
                    "LongFast",
                )
            )
            events.append(
                (
                    heard - 60,
                    {
                        **base,
                        **radio,
                        "id": i * 10 + 2,
                        "type": "position",
                        "payload": {
                            "latitude_i": round(lat * 1e7),
                            "longitude_i": round(lon * 1e7),
                            "altitude": 40 + i * 9,
                        },
                    },
                    "LongFast",
                )
            )
            metrics: dict[str, Any] = {
                "battery_level": battery,
                "voltage": 3.3 + battery / 100,
                "channel_utilization": 8.5 + i,
                "air_util_tx": 0.4 + i / 10,
                "uptime_seconds": 3600 * (i + 2),
            }
            events.append(
                (
                    heard,
                    {**base, **radio, "id": i * 10 + 3, "type": "telemetry", "payload": metrics},
                    "LongFast",
                )
            )
            if short == "WX01":
                env = {"temperature": 7.5, "relative_humidity": 81.0, "barometric_pressure": 1012.6}
                events.append(
                    (
                        heard - 30,
                        {**base, **radio, "id": i * 10 + 4, "type": "telemetry", "payload": env},
                        "LongFast",
                    )
                )
        bucket = math.floor(t / 600) * 600
        for k, (short, channel, text) in enumerate(_SIM_TEXTS):
            num = names[short]
            sent = float(bucket - 90 - k * 1900)
            to = 0xA1B2C3D4 if channel == "DM" else BROADCAST
            events.append(
                (
                    sent,
                    {
                        "from": num,
                        "to": to,
                        "id": 900 + k,
                        "type": "text",
                        "hops_away": 1,
                        "sender": "!a1b2c3d4",
                        "payload": {"text": text},
                    },
                    "PKI" if channel == "DM" else channel,
                )
            )
        for at, env, channel in sorted(events, key=lambda e: e[0]):
            if at <= t:
                feed.envelope(env, channel, "!a1b2c3d4", datetime.fromtimestamp(at, UTC))
        return feed.log.state(now)


__all__ = [
    "ATTRIBUTION",
    "ATTRIBUTION_URL",
    "MeshtasticMqtt",
    "SimulatedMesh",
    "node_id",
    "topic_filters",
]
