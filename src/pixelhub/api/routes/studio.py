"""Private studio library and on-demand original GIF exports."""

from __future__ import annotations

import io
from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from PIL import Image
from pydantic import BaseModel, Field

from pixelhub.api.deps import HubDep, csrf_guard, require_session
from pixelhub.apps.living_city import CityScene
from pixelhub.apps.living_city.art import Scene
from pixelhub.apps.living_city.render import animate
from pixelhub.apps.pets import preview
from pixelhub.apps.pets.sprites import Species
from pixelhub.apps.pets.tank import Theme, aquarium
from pixelhub.apps.pixel_studio import StudioConfig, Style, crystal, decode, poster
from pixelhub.apps.valley import ValleyApp, ValleyConfig, load
from pixelhub.sdk import Canvas

router = APIRouter(
    prefix="/api/studio",
    tags=["artwork"],
    dependencies=[Depends(require_session), Depends(csrf_guard)],
)


class Upload(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    image: str = Field(min_length=4, max_length=960000)


@router.get("/media")
def library(hub: HubDep) -> list[dict[str, Any]]:
    return list(hub.library.entries.values())


@router.post("/media", status_code=201)
async def upload(hub: HubDep, body: Upload) -> dict[str, Any]:
    try:
        return await hub.library.upload(body.name, body.image)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/media/{key}")
async def remove(hub: HubDep, key: str) -> dict[str, bool]:
    if key not in hub.library.files:
        raise HTTPException(404, "Picture not found")
    await hub.library.remove(key)
    return {"removed": True}


def movie(frames: list[Image.Image], durations: list[int]) -> Response:
    # GIF delays are unsigned 16-bit centiseconds. Pillow coalesces identical frames.
    unique: list[Image.Image] = []
    delays: list[int] = []
    for frame, ms in zip(frames, durations, strict=True):
        if unique and unique[-1] == frame:
            delays[-1] = min(655350, delays[-1] + ms)
        else:
            unique.append(frame)
            delays.append(min(655350, ms))
    buf = io.BytesIO()
    unique[0].save(
        buf,
        "GIF",
        save_all=True,
        append_images=unique[1:],
        duration=delays,
        loop=0,
        optimize=False,
    )
    return Response(
        buf.getvalue(), media_type="image/gif", headers={"Cache-Control": "private, no-store"}
    )


@router.get("/media/{key}")
def print_media(
    hub: HubDep,
    key: str,
    *,
    style: Style = "original",
    fit: Literal["fit", "fill"] = "fit",
    colours: Literal["4", "8", "16", "32", "64", "256"] = "32",
    pixels: Literal["64", "128", "192", "320", "512"] = "192",
    speed: Literal["50", "100", "150", "200"] = "100",
) -> Response:
    c = StudioConfig.model_validate(
        {"style": style, "fit": fit, "colours": int(colours), "pixels": int(pixels)}
    )
    if key == "crystal":
        return movie(
            [poster(crystal(i), c, (192, 108), paper=False) for i in range(48)],
            [10000 // int(speed)] * 48,
        )
    data = hub.library.files.get(key)
    if not data:
        raise HTTPException(404, "Picture not found")
    clip = decode(data)
    return movie(
        [poster(f, c, (192, 108), paper=False) for f in clip.frames],
        [
            max(20, (b - a) * 100 // int(speed))
            for a, b in zip([0, *clip.ends[:-1]], clip.ends, strict=True)
        ],
    )


def sample(draw: Callable[[int], Image.Image], *, moving: bool) -> Response:
    if moving:
        return movie([draw(tick) for tick in range(48)], [120, 130] * 24)
    buf = io.BytesIO()
    draw(0).save(buf, format="PNG")
    return Response(buf.getvalue(), media_type="image/png")


@router.get("/pets/{species}")
def pet(species: Species, *, moving: bool = False) -> Response:
    return sample(lambda t: preview(species, 160, 80, t), moving=moving)


@router.get("/aquarium/{theme}")
def tank(theme: Theme, *, moving: bool = False) -> Response:
    def draw(t: int) -> Image.Image:
        canvas = Canvas(160, 80)
        aquarium(canvas, theme, 4, 2, t, action="", elapsed=0, paper=False)
        return canvas.image

    return sample(draw, moving=moving)


@router.get("/worlds/{scene}")
def world(
    scene: CityScene,
    lighting: Literal["local", "day", "night", "twilight"] = "local",
    layer: Literal["none", "airship", "fireflies", "skyline"] = "none",
    atmosphere: Literal["automatic", "clear", "rain", "thunderstorm", "snow"] = "automatic",
    *,
    moving: bool = False,
) -> Response:
    if lighting == "local":
        lighting = (
            "night"
            if scene
            in {
                "alley",
                "highway",
                "aurora",
                "observatory",
                "tokyo",
                "skyline",
                "orbital",
                "market",
                "forest",
                "alien",
                "circuit",
            }
            else "day"
            if scene in {"falls", "summit", "ocean", "island", "arctic", "countryside"}
            else "twilight"
        )
    rain = {"rain": "rain", "snow": "snow", "thunderstorm": "rain"}.get(atmosphere, "")
    s = Scene(
        160,
        90,
        lighting,
        125,
        scene,
        paper=False,
        overcast=bool(rain),
        seed=100,
        clock_minutes=570,
        layer=layer,
        storm=atmosphere == "thunderstorm",
    )
    return sample(lambda t: animate(s, t, rain, flight=False), moving=moving)


@router.get("/valley/{target}")
async def chronicle(target: str, hub: HubDep) -> dict[str, Any]:
    runtime, shared = hub.target_app_runtime(target, "valley")
    state = runtime.app.plugin.state()
    if not state.get("day") and runtime.storage.get("valley.0"):
        saved = ValleyApp(ValleyConfig())
        saved.world = load(runtime.storage, hub.clock.now().date(), 42)
        state = saved.state()
    return {"shared": shared, **state}
