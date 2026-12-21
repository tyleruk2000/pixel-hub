"""An allowlist for music metadata. Artwork is inline pixel data, never a URL."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

if TYPE_CHECKING:
    from typing import Self

Swatch = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
Row = Annotated[str, Field(pattern=r"^[0-9A-Fa-f]{1,32}$")]
Seconds = Annotated[float, Field(strict=True, ge=0, le=604800)]
Name = Annotated[str, Field(min_length=1, max_length=128)]


class MusicConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source: Literal["homeassistant", "push", "simulated"] = Field(
        default="homeassistant",
        description="Show your own local media. Simulated uses an offline example labelled SIM.",
    )
    entity: str = Field(
        default="media_player.living_room",
        pattern=r"^media_player\.[a-z0-9_]+$",
        max_length=255,
        title="Home Assistant player",
        description="Local media player entity in Settings → Home Assistant.",
    )
    push_key: str = Field(
        default="",
        pattern="^(?:[a-z0-9][a-z0-9_-]{0,31})?$",
        title="Push key ID",
        description="Create a push key in Settings → Custom sources. Enter its ID here.",
    )

    @model_validator(mode="after")
    def _push(self) -> Self:
        if self.source == "push" and not self.push_key:
            raise ValueError("Enter the player push key ID.")
        return self


class Cover(BaseModel):
    model_config = ConfigDict(extra="forbid")
    palette: list[Swatch] = Field(min_length=1, max_length=16)
    rows: list[Row] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _pixels(self) -> Self:
        if any(
            len(line) != len(self.rows) or any(int(x, 16) >= len(self.palette) for x in line)
            for line in self.rows
        ):
            raise ValueError("Use a square grid of valid palette indices.")
        return self


class Track(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)
    status: Literal["playing", "paused", "buffering", "idle", "off"]
    title: Name | None = None
    artist: Name | None = None
    album: Name | None = None
    position_s: Seconds | None = None
    duration_s: Seconds | None = None
    cover: Cover | None = None

    @field_validator("title", "artist", "album")
    @classmethod
    def _plain(cls, text: str | None) -> str | None:
        if text and (
            "://" in text or text.startswith(("/", "file:", "data:")) or not text.isprintable()
        ):
            raise ValueError("Only plain player labels are supported.")
        return text

    @model_validator(mode="after")
    def _progress(self) -> Self:
        if (
            self.position_s is not None
            and self.duration_s is not None
            and self.position_s > self.duration_s
        ):
            raise ValueError("Position is outside the track.")
        return self

    @classmethod
    def from_ha(cls, data: JsonValue) -> Track | None:
        if not isinstance(data, dict):
            return None
        raw = data.get("attributes")
        attrs = raw if isinstance(raw, dict) else {}
        return cls.model_validate(
            {
                "status": data.get("state"),
                "title": attrs.get("media_title"),
                "artist": attrs.get("media_artist"),
                "album": attrs.get("media_album_name"),
                "position_s": attrs.get("media_position"),
                "duration_s": attrs.get("media_duration"),
            }
        )


@dataclass(frozen=True, slots=True)
class View:
    track: Track | None = None
    simulated: bool = False
    updated: datetime | None = None

    @property
    def label(self) -> str:
        if not self.track:
            return "--"
        return {
            "playing": "Now playing",
            "paused": "Paused",
            "buffering": "Buffering",
            "idle": "Idle",
            "off": "Off",
        }[self.track.status]
