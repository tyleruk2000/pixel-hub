"""Small allowlists shared by live providers and incoming push documents."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from pixelhub.sdk.sources import SOURCE_ID_PATTERN


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")


PushKey = Annotated[
    str,
    Field(
        pattern=SOURCE_ID_PATTERN,
        description="Push source ID from Settings → Custom sources. Only used in push mode.",
    ),
]


class GamingConfig(Settings):
    source: Literal["simulated", "steam", "push"] = Field(
        default="simulated",
        description="Steam needs steam_api_key and steam_player_id in Settings → API credentials. "
        "Add steam_friends for opt-in online counts.",
    )
    push_key: PushKey = "gaming"


class PcConfig(Settings):
    source: Literal["simulated", "host", "push"] = Field(
        default="simulated",
        description="Host shows CPU, RAM and disk on this server. "
        "Choose push for GPU, FPS and temperatures from your own PC.",
    )
    push_key: PushKey = "pc"


class MediaConfig(Settings):
    source: Literal["simulated", "plex", "jellyfin", "push"] = Field(
        default="simulated",
        description="In Settings → API credentials, set plex_connection or jellyfin_connection "
        "to https://server/base|TOKEN.",
    )
    allow_private: bool = Field(
        default=False,
        description="Allow a trusted media server on the local network. HTTPS is required.",
    )
    latest: bool = Field(
        default=False,
        description="Jellyfin only. Show recent additions instead of sessions. "
        "Requires jellyfin_user_id in API credentials.",
    )
    push_key: PushKey = "media"


class Reading(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, allow_inf_nan=False, strict=True)


Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Percent = Annotated[float, Field(ge=0, le=100)]
Count = Annotated[int, Field(ge=0, le=2**31 - 1)]
Temperature = Annotated[float, Field(ge=-100, le=250)]


class Gaming(Reading):
    game: Title | None = None
    status: Literal["playing", "recent", "online", "offline", "unknown"] = "unknown"
    minutes: Count | None = None
    unlocked: Count | None = None
    achievements: Count | None = None
    friends_online: Count | None = None

    @model_validator(mode="after")
    def valid(self) -> Self:
        if (
            self.unlocked is not None
            and self.achievements is not None
            and self.unlocked > self.achievements
        ):
            raise ValueError("Unlocked count exceeds total")
        return self


class Pc(Reading):
    cpu_percent: Percent | None = None
    gpu_percent: Percent | None = None
    memory_percent: Percent | None = None
    disk_percent: Percent | None = None
    cpu_c: Temperature | None = None
    gpu_c: Temperature | None = None
    fps: float | None = Field(default=None, ge=0, le=10000)


class Media(Reading):
    title: Title | None = None
    series: Title | None = None
    status: Literal["playing", "paused", "buffering", "idle", "latest", "unknown"] = "unknown"
    position_s: float | None = Field(default=None, ge=0, le=10**8)
    duration_s: float | None = Field(default=None, gt=0, le=10**8)
    recent: list[Title] = Field(default_factory=list, max_length=3)


GAME_DEMO = Gaming(
    game="Alpine Drift",
    status="playing",
    minutes=2550,
    unlocked=18,
    achievements=30,
    friends_online=4,
)
PC_DEMO = Pc(cpu_percent=38, gpu_percent=84, memory_percent=56, cpu_c=57, gpu_c=72, fps=144)
MEDIA_DEMO = Media(
    title="The Sound of Ice",
    series="Northern Lights",
    status="playing",
    position_s=1264,
    duration_s=3072,
)
