"""Gaming, PC and media panels with separate subscriptions per running instance."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar
from uuid import uuid4

from pydantic import ValidationError

from pixelhub.apps.entertainment.model import (
    GAME_DEMO,
    MEDIA_DEMO,
    PC_DEMO,
    GamingConfig,
    Media,
    MediaConfig,
    PcConfig,
    Reading,
)
from pixelhub.apps.entertainment.providers import MediaServer, SteamPlayer
from pixelhub.apps.entertainment.screens import draw
from pixelhub.apps.native import PROFILES, MinutePage
from pixelhub.providers.host_metrics import HostMetrics
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    DataState,
    Freshness,
    RenderContext,
    UpdateContext,
)
from pixelhub.sdk.push import read_push
from pixelhub.sdk.sources import PUSH, CustomSourceRef

if TYPE_CHECKING:
    from datetime import datetime

    from pydantic import JsonValue

    from pixelhub.sdk import DataSubscription

__all__ = [
    "GamingApp",
    "GamingConfig",
    "MediaCentreApp",
    "MediaConfig",
    "PcConfig",
    "PcTelemetryApp",
]

ConfigT = TypeVar("ConfigT", bound=GamingConfig | MediaConfig | PcConfig)


@dataclass(frozen=True, slots=True)
class View:
    reading: Reading | None = None
    freshness: Freshness = field(default_factory=lambda: Freshness(DataState.WAITING))
    updated: datetime | None = None
    notice: str = ""


class _Panel(MinutePage[ConfigT]):
    example: ClassVar[Reading]

    def __init__(self, config: ConfigT) -> None:
        super().__init__(config)
        self._simulate = config.source == "simulated"
        self._feed: DataSubscription[JsonValue] | None = None
        self._view = View()
        self._notice = ""

    async def start(self, ctx: AppContext) -> None:
        c = self.config
        self._notice = ""
        source = {
            "push": PUSH,
            "host": HostMetrics.id,
            "steam": SteamPlayer.id,
            "plex": MediaServer.id,
            "jellyfin": MediaServer.id,
        }
        self._simulate = c.source == "simulated" or ctx.is_simulated(source[c.source])
        if self._simulate:
            return
        if c.source == "push":
            try:
                self._feed = ctx.subscribe_source(CustomSourceRef(source=c.push_key))
            except (LookupError, ValueError, RuntimeError):
                self._notice = "Set push key"
        elif isinstance(c, GamingConfig):
            key = ctx.secret("steam_api_key")
            player = ctx.secret("steam_player_id")
            if key and player:
                self._feed = ctx.subscribe(
                    SteamPlayer(key, player, ctx.secret("steam_friends") or "")
                )
            else:
                self._notice = "Set Steam keys"
        elif isinstance(c, PcConfig):
            self._feed = ctx.subscribe(HostMetrics("system"))
        elif isinstance(c, MediaConfig):
            self._media(ctx, c)

    def _media(self, ctx: AppContext, c: MediaConfig) -> None:
        connection = ctx.secret(f"{c.source}_connection")
        if not connection:
            self._notice = f"Set {c.source.title()} key"
            return
        user = None
        client = ""
        if c.source == "plex":
            stored = ctx.storage.get("plex_client")
            client = stored if isinstance(stored, str) else uuid4().hex
            ctx.storage.set("plex_client", client)
        elif c.latest:
            user = ctx.secret("jellyfin_user_id")
            if not user:
                self._notice = "Set user ID"
                return
        self._feed = ctx.subscribe(
            MediaServer(
                c.source, connection, user=user, client_id=client, allow_private=c.allow_private
            )
        )

    async def stop(self) -> None:
        if self._feed:
            self._feed.close()
        self._feed = None
        self._view = View()

    def _sample(self, now: datetime) -> View:  # noqa: PLR0911 - one return per data state
        if self._simulate:
            example = self.example
            if isinstance(self.config, MediaConfig) and self.config.latest:
                example = Media(status="latest", recent=["Ice Roads", "The Canopy", "Signal Hill"])
            return View(example, Freshness(DataState.OK, simulated=True), now)
        data = Freshness.of(self._feed, now)
        snap = self._feed.snapshot if self._feed else None
        if not snap:
            return View(freshness=data, notice=self._notice)
        if snap.is_stale(now):
            return View(None, data, snap.fetched_at, "Stale data")
        value = snap.value
        if self.config.source == "push":
            if snap.simulated:
                return View(self.example, data, snap.fetched_at)
            push = read_push(value, now)
            if not push or push.expired or not push.data:
                return View(None, Freshness(DataState.WAITING), None, "Awaiting push")
            value = push.data
        try:
            reading = type(self.example).model_validate(value)
        except ValidationError:
            return View(None, Freshness(DataState.ERROR), None, "Check data")
        return View(reading, data, snap.fetched_at)

    async def update(self, ctx: UpdateContext) -> None:
        self._view = self._sample(ctx.now)

    def state(self) -> dict[str, Any]:
        view = self._view
        return {
            **(view.reading.model_dump(mode="json") if view.reading else {}),
            "simulated": view.freshness.simulated,
            "stale": view.freshness.state == DataState.STALE,
            "updated": view.updated.isoformat() if view.updated else None,
            "notice": view.notice or None,
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        source = self.config.source
        label = {
            "host": "Local host",
            "steam": "Steam",
            "push": "Push",
            "simulated": "",
            "plex": "Plex",
            "jellyfin": "Jellyfin",
        }[source]
        draw(canvas, ctx, self.manifest.name, label, self._sample(ctx.now))


class GamingApp(_Panel[GamingConfig]):
    manifest = AppManifest(
        id="gaming",
        name="Gaming",
        version="1.0.0",
        author="PixelHub",
        description="Current or recent game, playtime, achievements and online friends "
        "from Steam or a push key.",
        icon_art=(".......", ".#####.", "#######", "##.##.#", "#...###", "##.#..#", "#.....#"),
        profiles=PROFILES,
        min_width=64,
        min_height=32,
        refresh_interval=5,
        frame_interval=2,
        required_providers=(SteamPlayer.id, PUSH),
        attribution="Steam data by Valve. PixelHub is independent and unaffiliated.",
        attribution_url="https://steamcommunity.com/dev/apiterms",
    )
    Config = GamingConfig
    example = GAME_DEMO
    sensitive_state = frozenset(GAME_DEMO.model_fields_set)


class PcTelemetryApp(_Panel[PcConfig]):
    manifest = AppManifest(
        id="pc_telemetry",
        name="PC telemetry",
        version="1.0.0",
        author="PixelHub",
        description="CPU, memory and disk on this host, or push your own GPU, "
        "temperature and FPS readings.",
        icon_art=(".......", "#######", "#...#.#", "#.#.#.#", "#.#.###", "#######", "..###.."),
        profiles=PROFILES,
        category=AppCategory.DIAGNOSTICS,
        min_width=64,
        min_height=32,
        refresh_interval=2,
        frame_interval=2,
        required_providers=(HostMetrics.id, PUSH),
    )
    Config = PcConfig
    example = PC_DEMO
    sensitive_state = frozenset(type(PC_DEMO).model_fields)


class MediaCentreApp(_Panel[MediaConfig]):
    manifest = AppManifest(
        id="media_centre",
        name="Media centre",
        version="1.0.0",
        author="PixelHub",
        description="Playback progress from Plex or Jellyfin, recent Jellyfin additions, "
        "or a push key.",
        icon_art=(".......", "#######", "#.#...#", "#.##..#", "#.#...#", "#######", "......."),
        profiles=PROFILES,
        min_width=64,
        min_height=32,
        refresh_interval=5,
        frame_interval=2,
        required_providers=(MediaServer.id, PUSH),
    )
    Config = MediaConfig
    example = MEDIA_DEMO
    sensitive_state = frozenset(Media.model_fields)
