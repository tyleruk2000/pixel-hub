"""A shared companion and a fish tank. Wall time advances both while off screen."""

from __future__ import annotations

from typing import Any, Literal, TypeVar

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pixelhub.apps.native import PROFILES, MinutePage, paper_time
from pixelhub.sdk import (
    ActionError,
    AppAction,
    AppContext,
    AppManifest,
    Canvas,
    RenderContext,
    RenderProfile,
    UpdateContext,
)

from .companions import portrait
from .sprites import FRIENDS, Habitat, Species
from .tank import Theme, aquarium

FPS = 8
DAY = 86400
REACTION = 5


class PetsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    species: Species = "cat"
    name: str = Field(
        default="",
        max_length=12,
        pattern=r"^[ -~]*$",
        description="Leave blank for each pet's own name. Up to 12 printable English characters.",
    )
    habitat: Literal["auto", "meadow", "lagoon", "starlight"] = Field(
        default="auto", description="Auto uses your pet's favourite place."
    )
    show_name: bool = True


class AquariumConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme: Theme = "reef"
    fish: int = Field(
        default=4, ge=1, le=6, description="Number of fish to show. The whole shoal grows together."
    )


class History(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    born: float
    feeds: int = Field(default=0, ge=0)
    plays: int = Field(default=0, ge=0)
    pets: int = Field(default=0, ge=0)
    last: Literal["", "feed", "play", "pet", "tap"] = ""
    at: float = 0

    def reaction(self, now: float) -> str:
        return self.last if 0 <= now - self.at < REACTION else ""

    def age(self, now: float) -> int:
        return max(0, int((now - self.born) // DAY))

    def growth(self, now: float) -> int:
        """Meals bring the next stage closer by 4 hours each."""
        hours = max(0, now - self.born) / 3600 + self.feeds * 4
        return sum(hours >= milestone for milestone in (24, 72, 168))


C = TypeVar("C", bound=BaseModel)


class Companion(MinutePage[C]):
    key = "shoal"

    def __init__(self, config: C) -> None:
        super().__init__(config)
        self.history = History(born=0)
        self.now = 0.0

    async def start(self, ctx: AppContext) -> None:
        self.now = ctx.now.timestamp()
        try:
            self.history = History.model_validate(ctx.storage.get(self.key))
        except ValidationError:
            self.history = History(born=self.now)
            ctx.storage.set(self.key, self.history.model_dump())

    async def update(self, ctx: UpdateContext) -> None:
        self.now = ctx.now.timestamp()

    async def on_action(self, action_id: str, ctx: AppContext) -> None:
        if not self.manifest.action(action_id):
            raise ActionError(f"Unknown action {action_id!r}")
        self.now = self.history.at = ctx.now.timestamp()
        if action_id == "feed":
            self.history.feeds += 1
            self.history.last = "feed"
        elif action_id == "play":
            self.history.plays += 1
            self.history.last = "play"
        elif action_id == "pet":
            self.history.pets += 1
            self.history.last = "pet"
        else:
            self.history.last = "tap"
        ctx.storage.set(self.key, self.history.model_dump())
        ctx.request_render()

    def state(self) -> dict[str, Any]:
        return {
            "age_days": self.history.age(self.now),
            "feeds": self.history.feeds,
            "last_action": self.history.last,
            "reaction": self.history.reaction(self.now),
        }


class PetsApp(Companion[PetsConfig]):
    manifest = AppManifest(
        id="pets",
        name="Pixel pets",
        version="1.0.0",
        author="PixelHub",
        description="Meet twelve tiny companions. Give yours a name, share a snack or play ball. "
        "Each remembers your visits.",
        profiles=PROFILES,
        min_width=64,
        min_height=32,
        frame_interval=1 / FPS,
        refresh_interval=1,
        icon_art=("#.....#", "##...##", "#######", "#.#.#.#", "#.....#", ".#.#.#.", "..###.."),
        actions=(
            AppAction(id="feed", label="Feed", input="select"),
            AppAction(id="play", label="Play", input="next"),
            AppAction(id="pet", label="Pet", input="previous"),
        ),
    )
    Config = PetsConfig

    def __init__(self, config: PetsConfig) -> None:
        super().__init__(config)
        self.key = config.species
        friend = FRIENDS[config.species]
        self.name = config.name or friend.name
        self.habitat: Habitat = friend.habitat if config.habitat == "auto" else config.habitat

    def state(self) -> dict[str, Any]:
        return {
            **super().state(),
            "name": self.name,
            "species": self.config.species,
            "habitat": self.habitat,
            "plays": self.history.plays,
            "pets": self.history.pets,
            "friendship": self.history.feeds + self.history.plays + self.history.pets,
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        paper = ctx.profile == RenderProfile.EINK
        now = ctx.now.timestamp()
        portrait(
            canvas,
            self.config.species,
            self.habitat,
            self.name if self.config.show_name else "",
            0 if paper else int(now * FPS),
            action="" if paper else self.history.reaction(now),
            paper=paper,
        )


def preview(species: Species, width: int, height: int, tick: int) -> Image.Image:
    """An eight-frame-per-second sample with default habitat, independent of storage."""
    canvas = Canvas(width, height)
    friend = FRIENDS[species]
    portrait(canvas, species, friend.habitat, friend.name, tick, action="", paper=False)
    return canvas.image


class AquariumApp(Companion[AquariumConfig]):
    manifest = AppManifest(
        id="aquarium",
        name="Living aquarium",
        version="1.0.0",
        author="PixelHub",
        description="A shoal of tiny fish grows up over a week, even off screen. "
        "Drop in food to speed up growth or tap the glass.",
        profiles=PROFILES,
        min_width=64,
        min_height=32,
        frame_interval=1 / FPS,
        refresh_interval=1,
        icon_art=("....#..", "..###..", "#.####.", "####.##", "#.####.", "..###..", "....#.."),
        actions=(
            AppAction(id="feed", label="Feed fish", input="select"),
            AppAction(id="tap", label="Tap glass", input="next"),
        ),
    )
    Config = AquariumConfig

    def state(self) -> dict[str, Any]:
        return {
            **super().state(),
            "theme": self.config.theme,
            "fish": self.config.fish,
            "stage": ("fry", "juvenile", "adult", "mature")[self.history.growth(self.now)],
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        paper = ctx.profile == RenderProfile.EINK
        now = paper_time(ctx).now.timestamp()
        aquarium(
            canvas,
            self.config.theme,
            self.config.fish,
            self.history.growth(now),
            0 if paper else int(now * FPS),
            action="" if paper else self.history.reaction(now),
            elapsed=int((now - self.history.at) * FPS),
            paper=paper,
        )
