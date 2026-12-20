"""Tidevale. Three settlements on a shared clock, with an illustrated local paper."""

from __future__ import annotations

import asyncio
import textwrap
from datetime import date
from typing import Any, Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from pixelhub.apps.living_city import CityConfig, LivingCityApp
from pixelhub.apps.living_city.art import INK, WHITE, Scene
from pixelhub.apps.native import PROFILES, MinutePage
from pixelhub.apps.valley.art import paint
from pixelhub.apps.valley.gazette import Editor, Gazette
from pixelhub.apps.valley.model import PLACES, World
from pixelhub.apps.weather_icons import Icon, icon_for
from pixelhub.providers.openmeteo import ATTRIBUTION, ATTRIBUTION_URL, OpenMeteoForecast
from pixelhub.sdk import (
    AppContext,
    AppManifest,
    AppStorage,
    Canvas,
    RenderContext,
    RenderProfile,
    UpdateContext,
    load_font,
)
from pixelhub.sdk.hires import draw_fitted, style_for, wrap

GAZETTE_START = 45
PART = 11000
STORY_LINES = 24


class ValleyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    view: Literal["landscape", "gazette", "alternate"] = Field(
        default="landscape",
        description="Gazette for 15 seconds a minute. Paper alternates hourly.",
    )
    gazette_ai: Editor = Field(
        default="off",
        title="Local AI editor",
        description="Optional daily headline selection in Ollama on this hub. "
        "Only sends fixed headline options. Requires the selected local model.",
    )
    weather: bool = Field(
        default=True,
        description="Use local weather for the scenery. Set your location in Settings.",
    )
    seed: int = Field(
        default=42,
        ge=1,
        le=999999,
        description="Founding population seed. Only used on first run.",
    )


def save(world: World, storage: AppStorage) -> None:
    document = world.model_dump_json()
    parts = [document[i : i + PART] for i in range(0, len(document), PART)]
    for i, part in enumerate(parts):
        storage.set(f"valley.{i}", part)
    for key in storage.keys():  # noqa: SIM118 - AppStorage is not iterable
        if key.startswith("valley.") and int(key.split(".")[1]) >= len(parts):
            storage.delete(key)


def load(storage: AppStorage, today: date, seed: int) -> World:
    entries = storage.keys()
    keys = sorted(
        (k for k in entries if k.startswith("valley.")), key=lambda k: int(k.split(".")[1])
    )
    if not keys:
        return World.found(today, seed)
    return World.model_validate_json("".join(str(storage.get(k)) for k in keys))


def _led_gazette(canvas: Canvas, world: World, edition: tuple[str, ...]) -> None:
    w, h = canvas.width, canvas.height
    article = edition[0] if edition else world.chronicle[-1][11:]
    f = load_font("4x6")
    canvas.text(1, 0, "AI GAZETTE" if edition else "GAZETTE", f, (255, 189, 81))
    lines = textwrap.wrap(article, w // 4 - 1)
    if edition:
        more = textwrap.wrap(edition[1], w // 4 - 1)
        if len(lines) + len(more) <= (h - 7) // 6:
            lines.extend(more)
    if len(lines) > (h - 7) // 6:
        lines = [
            f"{len(world.people)} residents",
            f"{sum(world.houses)} homes",
            f"{world.births} births",
        ]
    for i, line in enumerate(lines):
        canvas.text(1, 7 + i * 6, line, f, WHITE)


def _draw_gazette(
    canvas: Canvas, ctx: RenderContext, world: World, edition: tuple[str, ...] = ()
) -> None:
    w, h = canvas.width, canvas.height
    if ctx.profile == RenderProfile.MATRIX:
        _led_gazette(canvas, world, edition)
        return
    style = style_for(ctx)
    ink = style.text
    canvas.image.paste(style.background, (0, 0, w, h))
    margin = max(10, w // 35)
    span = w - margin * 2
    title = min(w // 9, h // 6, 54)
    draw_fitted(
        canvas,
        style,
        margin,
        margin + title,
        "Valley Gazette · AI" if edition else "The Valley Gazette",
        size=title,
        width=span - 38,
        weight="semibold",
    )
    y = margin + title + 10
    canvas.rect(margin, y, span, 2, ink, filled=True)
    small = min(20, max(13, w // 32))
    y += small + 8
    draw_fitted(
        canvas,
        style,
        margin,
        y,
        f"{world.day}   /   {len(world.people)} residents   /   {sum(world.houses)} homes",
        size=small,
        width=span,
    )
    y += 10
    canvas.rect(margin, y, span, 1, ink, filled=True)
    size = min(34, max(18, span // 22))
    room = h - y - margin
    if w >= h:
        art_width = span * 2 // 5
        art_height = room
        span -= art_width + margin
        pos = (w - margin - art_width, y + 8)
    else:
        art_width = span
        art_height = room // 2
        pos = (margin, h - margin - art_height)
        h -= art_height + 10
    print_scene = Scene(
        art_width // 2,
        art_height // 2,
        "day",
        90,
        "valley",
        style.eink,
        overcast=False,
        seed=world.seed,
        season="summer",
    )
    inset = paint(
        print_scene,
        0,
        (world.houses[0], world.houses[1], world.houses[2]),
        (world.trees[0], world.trees[1], world.trees[2]),
        world.population,
        (world.rabbits, world.foxes, world.birds),
        "",
    )
    canvas.image.paste(inset.resize((art_width, art_height - 8), Image.Resampling.NEAREST), pos)
    entries = edition or tuple(entry[11:] for entry in reversed(world.chronicle[-4:]))
    for entry in entries:
        lines = wrap(entry, size, span, "semibold")
        if y + len(lines) * (size + 5) > h - margin and size > small:
            size = small
            lines = wrap(entry, size, span, "semibold")
        if y + len(lines) * (size + 5) > h - margin:
            break
        for line in lines:
            y += size + 5
            draw_fitted(canvas, style, margin, y, line, width=span, size=size, weight="semibold")
        size = small
        y += 12
    if y + small + 12 < h - margin:
        draw_fitted(
            canvas,
            style,
            margin,
            y + small + 6,
            f"Wildlife   /   {world.foxes} foxes   /   {world.birds} birds",
            width=span,
            size=small,
        )


class ValleyApp(MinutePage[ValleyConfig]):
    Config = ValleyConfig
    manifest = AppManifest(
        id="valley",
        name="Tidevale",
        version="1.0.0",
        author="PixelHub",
        description="Watch three islands grow and follow their daily Gazette. SIM.",
        min_width=64,
        min_height=32,
        profiles=PROFILES,
        frame_interval=0.125,
        refresh_interval=60,
        required_providers=(OpenMeteoForecast.id,),
        attribution=ATTRIBUTION,
        attribution_url=ATTRIBUTION_URL,
        icon_art=("...#...", "..###..", ".##.##.", "..###..", ".#...#.", "###.###", ".#...#."),
    )

    def __init__(self, config: ValleyConfig) -> None:
        super().__init__(config)
        self.sky = LivingCityApp(CityConfig(weather=config.weather))
        self.world: World | None = None
        self.storage: AppStorage | None = None
        self.editor = Gazette()

    async def start(self, ctx: AppContext) -> None:
        await self.sky.start(ctx)
        today = ctx.preferences.localize(ctx.now).date()
        self.storage = ctx.storage
        self.world = load(ctx.storage, today, self.config.seed)
        save(self.world, ctx.storage)

    async def update(self, ctx: UpdateContext) -> None:
        await self.sky.update(ctx)
        w = self.world
        today = ctx.preferences.localize(ctx.now).date()
        loc = ctx.preferences.location
        if w and self.storage and w.day < today:
            updated = w.model_copy(deep=True)
            await asyncio.to_thread(updated.advance, today, south=bool(loc and loc.latitude < 0))
            save(updated, self.storage)
            self.world = updated
        if self.world and self.storage:
            await self.editor.update(
                self.world, self.config.gazette_ai, self.storage, ctx.request_render
            )

    async def stop(self) -> None:
        await self.editor.stop()
        await self.sky.stop()
        self.storage = None

    def state(self) -> dict[str, Any]:
        w = self.world
        if not w:
            return {"simulated": True}
        names = {p.uid: p.name for p in w.people}
        return {
            "simulated": True,
            "day": str(w.day),
            "founded": str(w.founded),
            "places": dict(zip(PLACES, w.population, strict=True)),
            "homes": sum(w.houses),
            "residents": len(w.people),
            "births": w.births,
            "deaths": w.deaths,
            "wildlife": {"foxes": w.foxes, "rabbits": w.rabbits, "fish": w.fish, "birds": w.birds},
            "gazette_ai": self.editor.status,
            "edition": list(self.editor.lines),
            "gazette": w.chronicle[-STORY_LINES:][::-1],
            "cast": [
                {
                    "name": p.name,
                    "job": p.job,
                    "home": PLACES[p.home],
                    "age": p.age // 4,
                    "trait": p.trait,
                    "ambition": p.ambition,
                    "partner": names.get(p.partner or 0),
                    "generation": p.generation + 1,
                    "memories": p.memories,
                }
                for p in sorted(w.people, key=lambda p: p.uid)[:6]
            ],
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        world = self.world
        if not world:
            return
        paper = ctx.profile == RenderProfile.EINK
        local = ctx.preferences.localize(ctx.now)
        edition = local.hour % 2 == 0 if paper else local.second >= GAZETTE_START
        if self.config.view == "gazette" or (self.config.view == "alternate" and edition):
            _draw_gazette(canvas, ctx, world, self.editor.lines)
        else:
            self._view(canvas, ctx, world, paper=paper)
        scale = max(1, min(canvas.width // 150, canvas.height // 70))
        x = canvas.width - 15 * scale
        canvas.rect(x, 0, 15 * scale, 8 * scale, INK, filled=True)
        canvas.text(x + scale, scale, "SIM", load_font("4x6"), WHITE, scale=scale)

    def _view(self, canvas: Canvas, ctx: RenderContext, w: World, *, paper: bool) -> None:
        weather = self.sky._read(ctx.now, ctx.preferences)
        icon = icon_for(weather["weather_code"])
        rain = (
            "snow"
            if icon == Icon.SNOW
            else "rain"
            if icon in (Icon.RAIN, Icon.THUNDER, Icon.DRIZZLE)
            else ""
        )
        scale = max(1, round(max(canvas.image.size) / 350))
        scene = Scene(
            max(16, canvas.width // scale),
            max(16, canvas.height // scale),
            weather["phase"],
            weather["moon_angle"],
            "valley",
            paper,
            bool(rain),
            w.seed,
            season=weather["season"],
            storm=icon == Icon.THUNDER,
        )
        img = paint(
            scene,
            0 if paper else int(ctx.now.timestamp() * 8),
            (w.houses[0], w.houses[1], w.houses[2]),
            (w.trees[0], w.trees[1], w.trees[2]),
            w.population,
            (w.rabbits, w.foxes, w.birds),
            rain,
        )
        canvas.image.paste(img.resize(canvas.image.size, Image.Resampling.NEAREST))
