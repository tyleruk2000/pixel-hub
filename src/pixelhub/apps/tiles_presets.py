"""Ready-made tile pages the editor offers. Entity ids and topics are typical defaults;
the owner adjusts them to their installation (the entity picker and the topic
inspector show what exists).

Victron Venus OS (dbus-flashmq, verified against github.com/victronenergy/dbus-flashmq):
topics are ``N/<portal id>/<service type>/<device instance>/<D-Bus path>`` with JSON
payloads ``{"value": ...}``; the GX device keeps publishing only while it receives
``R/<portal id>/keepalive`` at least every 60 s, which PixelHub sends when a portal
id is set in Settings → MQTT. ``system/0`` paths are the GX device's own summary;
which of them exist depends on the installation.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from pixelhub.apps.tiles_model import TilePage

PORTAL_PLACEHOLDER = "PORTAL_ID"


class Preset(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    description: str
    page: TilePage


def _ha(label: str, entity: str, unit: str, **extra: Any) -> dict[str, Any]:  # noqa: ANN401
    return {
        "label": label,
        "source": {"kind": "homeassistant", "entity_id": entity},
        "expression": "state | number",
        "unit": unit,
        "decimals": 0,
        **extra,
    }


def _victron(label: str, portal: str, path: str, unit: str, **extra: Any) -> dict[str, Any]:  # noqa: ANN401
    return {
        "label": label,
        "source": {"kind": "mqtt", "topic": f"N/{portal}/system/0/{path}"},
        "expression": "value",
        "unit": unit,
        "decimals": 0,
        **extra,
    }


BATTERY_LOW = {"warn": 30, "alert": 15, "direction": "below"}
GRID_HIGH = {"warn": 3000, "alert": 5000}


def presets(portal_id: str = "") -> list[Preset]:
    portal = portal_id or PORTAL_PLACEHOLDER
    pages: list[tuple[str, str, str, dict[str, Any]]] = [
        (
            "energy-ha",
            "Energy: solar / battery / grid / load (Home Assistant)",
            "Common Home Assistant energy sensors; pick your own with the entity picker.",
            {
                "title": "Energy",
                "tiles": [
                    _ha("Solar", "sensor.solar_power", "W", kind="sparkline"),
                    _ha(
                        "Battery",
                        "sensor.battery_state_of_charge",
                        "%",
                        kind="gauge",
                        thresholds=BATTERY_LOW,
                    ),
                    _ha("Grid", "sensor.grid_power", "W", thresholds=GRID_HIGH),
                    _ha("Load", "sensor.house_consumption", "W"),
                ],
            },
        ),
        (
            "energy-victron",
            "Energy: solar / battery / grid / load (Victron Venus OS)",
            (
                "GX device summary topics over MQTT. Set the portal id in Settings → MQTT so "
                "PixelHub sends the keepalive."
            ),
            {
                "title": "Energy",
                "tiles": [
                    _victron("Solar", portal, "Dc/Pv/Power", "W", kind="sparkline"),
                    _victron(
                        "Battery",
                        portal,
                        "Dc/Battery/Soc",
                        "%",
                        kind="gauge",
                        thresholds=BATTERY_LOW,
                    ),
                    _victron("Batt V", portal, "Dc/Battery/Voltage", "V", decimals=1),
                    _victron("Batt W", portal, "Dc/Battery/Power", "W"),
                    _victron("Grid", portal, "Ac/Grid/L1/Power", "W", thresholds=GRID_HIGH),
                    _victron("Load", portal, "Ac/Consumption/L1/Power", "W"),
                ],
            },
        ),
        (
            "climate-ha",
            "Indoor / outdoor temperature (Home Assistant)",
            "Two temperature sensors with one decimal.",
            {
                "title": "Climate",
                "tiles": [
                    _ha("Indoor", "sensor.indoor_temperature", "°C", decimals=1),
                    _ha("Outdoor", "sensor.outdoor_temperature", "°C", decimals=1),
                ],
            },
        ),
        (
            "smart-home-ha",
            "Smart home status (Home Assistant)",
            "Doors, lights and presence as on/off indicators.",
            {
                "title": "Home",
                "tiles": [
                    {
                        "label": "Front door",
                        "source": {"kind": "homeassistant", "entity_id": "lock.front_door"},
                        "expression": "state",
                        "kind": "indicator",
                        "on_values": ["locked"],
                        "on_text": "LOCKED",
                        "off_text": "OPEN",
                        "off_color": "#eb2d2d",
                    },
                    {
                        "label": "Lights",
                        "source": {"kind": "homeassistant", "entity_id": "light.living_room"},
                        "expression": "state",
                        "kind": "indicator",
                    },
                    {
                        "label": "Home",
                        "source": {"kind": "homeassistant", "entity_id": "person.owner"},
                        "expression": "state",
                        "kind": "indicator",
                        "on_values": ["home"],
                        "on_text": "HOME",
                        "off_text": "AWAY",
                    },
                ],
            },
        ),
    ]
    return [
        Preset(id=pid, name=name, description=text, page=TilePage.model_validate(page))
        for pid, name, text, page in pages
    ]
