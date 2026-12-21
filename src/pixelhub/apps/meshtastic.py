"""Meshtastic: nodes, messages, network summary, favourite nodes and a map, read from
the JSON uplink of your Meshtastic MQTT gateway on your own broker.

Receive-only: PixelHub subscribes to ``<root>/2/json/<channel>/+`` and never
publishes (no downlink, nothing reaches the mesh). Direct-message text is hidden
by default; channel messages are shown (both can be changed).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.apps.mesh_app import MeshApp, topic_link
from pixelhub.apps.mesh_screens import MeshOptions
from pixelhub.providers.meshtastic import (
    ATTRIBUTION,
    ATTRIBUTION_URL,
    MeshtasticMqtt,
    topic_filters,
)
from pixelhub.sdk import AppCategory, AppManifest, RenderProfile
from pixelhub.sdk.topics import MQTT_PROVIDER

if TYPE_CHECKING:
    from pixelhub.providers.mesh import MeshState
    from pixelhub.sdk import AppContext, DataSubscription

Screen = Literal["nodes", "messages", "summary", "detail", "map"]
ROOT_PATTERN = r"^[A-Za-z0-9_\-]+(?:/[A-Za-z0-9_\-]+){0,4}$"
CHANNEL_PATTERN = r"^[A-Za-z0-9_\-]{1,32}$"
FAVOURITE_RE = re.compile(r"^(?:![0-9a-fA-F]{8}|[^/#+]{1,40})$")


def _screens() -> list[Screen]:
    return ["nodes", "messages", "summary", "detail", "map"]


class MeshtasticConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root_topic: str = Field(
        default="msh/EU_868",
        pattern=ROOT_PATTERN,
        description="The gateway's MQTT root topic: msh/<region> by default (e.g. msh/US, "
        "msh/EU_868, msh/ANZ). JSON output must be enabled on the gateway node.",
    )
    channels: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="Channel names to follow (e.g. LongFast). Empty: all channels.",
        json_schema_extra={"items": {"pattern": CHANNEL_PATTERN}},
    )
    favourites: list[str] = Field(
        default_factory=list,
        max_length=16,
        description="Nodes to watch: node ids (!a1b2c3d4) or short/long names.",
    )
    show_channel_text: bool = Field(default=True, description="Show channel message text.")
    show_direct_text: bool = Field(
        default=False, description="Show direct message text (off: only that one arrived)."
    )
    mention: str | None = Field(
        default=None,
        max_length=40,
        description="Raise mesh.message only for messages that mention this (your callsign or "
        "short name). Empty: every message (or the event channel).",
    )
    event_channel: str | None = Field(
        default=None,
        pattern=CHANNEL_PATTERN,
        description="Raise mesh.message only for this channel (direct messages always count).",
    )
    online_minutes: int = Field(default=60, ge=5, le=1440, description="Online = heard within.")
    lost_minutes: int = Field(
        default=120, ge=10, le=10080, description="A favourite not heard this long is lost."
    )
    battery_low: int = Field(default=20, ge=1, le=99, description="Low battery threshold (%).")
    screens: list[Screen] = Field(
        default_factory=_screens,
        min_length=1,
        description="Screens in the rotation.",
        json_schema_extra={"uniqueItems": True},
    )
    page_seconds: int = Field(default=8, ge=3, le=120, description="Seconds per page.")

    @field_validator("channels")
    @classmethod
    def _channels(cls, value: list[str]) -> list[str]:
        for item in value:
            if not re.match(CHANNEL_PATTERN, item):
                raise ValueError(f"not a channel name: {item!r}")
        return list(dict.fromkeys(value))

    @field_validator("favourites")
    @classmethod
    def _favourites(cls, value: list[str]) -> list[str]:
        out = [v.strip() for v in value if v.strip()]
        for item in out:
            if not FAVOURITE_RE.match(item):
                raise ValueError(f"not a node id or name: {item!r}")
        return list(dict.fromkeys(out))

    @field_validator("mention", "event_channel", mode="before")
    @classmethod
    def _blank(cls, value: object) -> object:
        return (value.strip() or None) if isinstance(value, str) else value

    @field_validator("screens")
    @classmethod
    def _unique(cls, value: list[Screen]) -> list[Screen]:
        return list(dict.fromkeys(value))


class MeshtasticApp(MeshApp[MeshtasticConfig]):
    manifest = AppManifest(
        id="meshtastic",
        name="Meshtastic",
        description="Nodes, messages, network summary and a map of your Meshtastic mesh, from "
        "your gateway's MQTT JSON uplink (receive-only).",
        icon="radio",
        icon_art=(
            ".#...#.",
            "#.#.#.#",
            ".#...#.",
            "..#.#..",
            "...#...",
            "..#.#..",
            ".#...#.",
        ),
        category=AppCategory.RADIO_SPACE,
        version="0.1.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        refresh_interval=15.0,
        frame_interval=1.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd"),
        required_providers=(MeshtasticMqtt.id, MQTT_PROVIDER),
        attribution=ATTRIBUTION,
        attribution_url=ATTRIBUTION_URL,
    )
    Config = MeshtasticConfig
    title = "MESH"
    hires_title = "Meshtastic"
    source_words = "Meshtastic via MQTT"

    def options(self) -> MeshOptions:
        c = self.config
        return MeshOptions(
            favourites=tuple(c.favourites),
            show_channel_text=c.show_channel_text,
            show_direct_text=c.show_direct_text,
            online_minutes=c.online_minutes,
            battery_low=c.battery_low,
            page_seconds=c.page_seconds,
            name="MESH",
        )

    def _subscribe(self, ctx: AppContext) -> DataSubscription[MeshState] | str:
        home = ctx.preferences.location
        provider = MeshtasticMqtt(
            topic_link(ctx),
            topic_filters(self.config.root_topic, tuple(self.config.channels)),
            latitude=home.latitude if home else None,
            longitude=home.longitude if home else None,
        )
        return ctx.subscribe(provider)

    def _message_matches(self, text: str | None, channel: str, *, direct: bool) -> bool:
        c = self.config
        if c.mention is not None:
            return direct or (text is not None and c.mention.lower() in text.lower())
        if c.event_channel is not None:
            return direct or channel == c.event_channel
        return True


PLUGIN = MeshtasticApp
