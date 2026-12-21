"""MeshCore (experimental): nodes and repeaters heard, message activity and a map, from
the packets your repeater logs to MQTT through ``meshcoretomqtt``.

Receive-only and deliberately limited to what is verifiable: adverts are decoded
(name, kind, position, hops, SNR at your repeater); messages are counted, never
read (they are encrypted). See docs/radio.md for why there is no companion-radio
source yet.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.apps.mesh_app import MeshApp, topic_link
from pixelhub.apps.mesh_screens import MeshOptions
from pixelhub.providers.meshcore import ATTRIBUTION, ATTRIBUTION_URL, MeshCoreMqtt, topic_filters
from pixelhub.sdk import AppCategory, AppManifest, RenderProfile
from pixelhub.sdk.topics import MQTT_PROVIDER

if TYPE_CHECKING:
    from pixelhub.providers.mesh import MeshState
    from pixelhub.sdk import AppContext, DataSubscription

Screen = Literal["nodes", "messages", "summary", "detail", "map"]


def _screens() -> list[Screen]:
    return ["nodes", "summary", "messages", "map"]


class MeshCoreConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root_topic: str = Field(
        default="meshcore",
        pattern=r"^[A-Za-z0-9_\-]+(?:/[A-Za-z0-9_\-]+){0,3}$",
        description="meshcoretomqtt's topic root (its default topics are "
        "meshcore/{IATA}/{PUBLIC_KEY}/packets).",
    )
    iata: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9]{2,8}$",
        description="Only this location code (the {IATA} part). Empty: all.",
    )
    favourites: list[str] = Field(
        default_factory=list,
        max_length=16,
        description="Nodes to watch, by advertised name or public-key prefix (12 hex digits).",
    )
    online_minutes: int = Field(default=120, ge=5, le=1440, description="Online = heard within.")
    lost_minutes: int = Field(
        default=720,
        ge=30,
        le=10080,
        description="A favourite not heard this long is lost (adverts are infrequent).",
    )
    screens: list[Screen] = Field(
        default_factory=_screens,
        min_length=1,
        description="Screens in the rotation.",
        json_schema_extra={"uniqueItems": True},
    )
    page_seconds: int = Field(default=8, ge=3, le=120, description="Seconds per page.")

    @field_validator("favourites")
    @classmethod
    def _favourites(cls, value: list[str]) -> list[str]:
        out = [v.strip() for v in value if v.strip()]
        for item in out:
            if not re.match(r"^[^/#+]{1,32}$", item):
                raise ValueError(f"not a node name or key prefix: {item!r}")
        return list(dict.fromkeys(out))

    @field_validator("iata", mode="before")
    @classmethod
    def _blank(cls, value: object) -> object:
        return (value.strip().upper() or None) if isinstance(value, str) else value

    @field_validator("screens")
    @classmethod
    def _unique(cls, value: list[Screen]) -> list[Screen]:
        return list(dict.fromkeys(value))


class MeshCoreApp(MeshApp[MeshCoreConfig]):
    manifest = AppManifest(
        id="meshcore",
        name="MeshCore (experimental)",
        description="Nodes, repeaters and message activity your MeshCore repeater hears, via "
        "meshcoretomqtt on your MQTT broker. Experimental, receive-only.",
        icon="radio",
        icon_art=(
            "#.....#",
            ".#...#.",
            "..###..",
            ".##.##.",
            "..###..",
            ".#...#.",
            "#.....#",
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
        required_providers=(MeshCoreMqtt.id, MQTT_PROVIDER),
        attribution=ATTRIBUTION,
        attribution_url=ATTRIBUTION_URL,
    )
    Config = MeshCoreConfig
    title = "MESHCORE"
    hires_title = "MeshCore"
    source_words = "MeshCore via meshcoretomqtt (experimental)"

    def options(self) -> MeshOptions:
        c = self.config
        return MeshOptions(
            favourites=tuple(c.favourites),
            show_channel_text=False,
            show_direct_text=False,
            online_minutes=c.online_minutes,
            battery_low=1,
            page_seconds=c.page_seconds,
            name="MESHCORE",
        )

    def _subscribe(self, ctx: AppContext) -> DataSubscription[MeshState] | str:
        home = ctx.preferences.location
        provider = MeshCoreMqtt(
            topic_link(ctx),
            topic_filters(self.config.root_topic, self.config.iata),
            latitude=home.latitude if home else None,
            longitude=home.longitude if home else None,
        )
        return ctx.subscribe(provider)


PLUGIN = MeshCoreApp
