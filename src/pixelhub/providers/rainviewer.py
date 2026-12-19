"""Latest observed composite, centred on the requested coordinates."""

from __future__ import annotations

import asyncio
import io
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Literal

from PIL import Image, ImageChops, ImageDraw, ImageFilter
from pydantic import AwareDatetime, BaseModel, Field

from pixelhub.providers.base import Provider, get_json
from pixelhub.providers.netguard import read_limited

if TYPE_CHECKING:
    import httpx

INDEX = "https://api.rainviewer.com/public/weather-maps.json"
ATTRIBUTION = "Weather data by RainViewer"
LINK = "https://www.rainviewer.com/"
SIZE = 256


class _Frame(BaseModel):
    path: str = Field(pattern=r"^/v2/radar/[a-zA-Z0-9_-]{1,64}$")
    time: AwareDatetime


class _Radar(BaseModel):
    past: list[_Frame] = Field(min_length=1, max_length=64)


class _Index(BaseModel):
    host: Literal["https://tilecache.rainviewer.com"]
    radar: _Radar


@dataclass(frozen=True, slots=True)
class RadarTile:
    time: datetime
    pixels: bytes
    mask: bytes
    echo_percent: float | None
    coverage_percent: float


def _tile(time: datetime, image: Image.Image, mask: Image.Image) -> RadarTile:
    # The coverage mask is opaque *outside* the network. Transparent radar pixels
    # there must never count as observations of clear skies.
    visible = ImageChops.invert(mask.point(lambda a: 255 if a else 0))
    covered = visible.histogram()[255]
    alpha = ImageChops.multiply(image.getchannel("A"), visible)
    image.putalpha(alpha)
    echo = SIZE * SIZE - alpha.histogram()[0]
    return RadarTile(
        time,
        image.tobytes(),
        visible.tobytes(),
        100 * echo / covered if covered else None,
        100 * covered / (SIZE * SIZE),
    )


def _decode(content: bytes) -> Image.Image:
    with Image.open(io.BytesIO(content), formats=["PNG"]) as image:
        if image.size != (SIZE, SIZE):
            raise ValueError("Unexpected radar tile size")
        return image.convert("RGBA")


async def _png(client: httpx.AsyncClient, url: str) -> Image.Image:
    async with client.stream("GET", url, follow_redirects=False) as response:
        response.raise_for_status()
        content = await read_limited(response, 512 * 1024)
    return await asyncio.to_thread(_decode, content)


class SimulatedRadar:
    def sample(self, now: datetime) -> RadarTile:
        stamp = now.astimezone(UTC).replace(second=0, microsecond=0)
        # Irregular bands of synthetic echoes. Fixed seed keeps previews reproducible.
        field = Image.new("L", (SIZE, SIZE), 12)
        draw = ImageDraw.Draw(field)
        draw.line([(-18, 206), (78, 158), (98, 98), (168, 6)], fill=142, width=48)
        for x, y, r in [(53, 164, 27), (109, 92, 36), (138, 38, 29), (217, 195, 18)]:
            draw.ellipse((x - r, y - r, x + r, y + r), fill=208)
        field = field.filter(ImageFilter.GaussianBlur(13))
        rng = random.Random(167)  # noqa: S311 - fixed texture, no security use
        for edge, amount in [(15, 0.36), (49, 0.21), (128, 0.12)]:
            noise = Image.frombytes("L", (edge, edge), rng.randbytes(edge * edge))
            field = Image.blend(field, noise.resize(field.size), amount)
        image = Image.new("RGBA", field.size)
        for level, colour in [
            (114, "#70c2e9"),
            (131, "#00a3e0"),
            (147, "#005588"),
            (162, "#fdbb14"),
            (183, "#ff5500"),
        ]:
            image.paste(
                colour,
                (0, 0, SIZE, SIZE),
                field.point([255 if v >= level else 0 for v in range(256)]),
            )
        return _tile(stamp, image, Image.new("L", (SIZE, SIZE)))


class RainViewer(Provider[RadarTile]):
    id = "rainviewer"
    source = "RainViewer"
    refresh_interval = timedelta(minutes=10)
    stale_after = timedelta(minutes=30)
    min_request_interval = timedelta(seconds=4)
    backoff_base = timedelta(minutes=2)
    timeout = timedelta(seconds=25)

    def __init__(self, latitude: float, longitude: float, zoom: int) -> None:
        self.latitude = round(latitude, 2)
        self.longitude = round(longitude, 2)
        self.zoom = zoom
        self._mask: Image.Image | None = None
        self._mask_time: datetime | None = None
        self._frame: _Frame | None = None
        self._last: RadarTile | None = None

    @property
    def params(self) -> tuple[float, float, int]:
        return self.latitude, self.longitude, self.zoom

    async def fetch(self, client: httpx.AsyncClient) -> RadarTile:
        index = await get_json(client, INDEX, _Index, max_bytes=32768)
        last = max(index.radar.past, key=lambda f: f.time)
        if self._frame == last and self._last is not None:
            return self._last
        coords = f"{SIZE}/{self.zoom}/{self.latitude:.2f}/{self.longitude:.2f}"
        if (
            self._mask is None
            or self._mask_time is None
            or last.time - self._mask_time >= timedelta(days=1)
        ):
            mask = await _png(client, f"{index.host}/v2/coverage/0/{coords}/0/0_0.png")
            self._mask = mask.getchannel("A")
            self._mask_time = last.time
        image = await _png(client, f"{index.host}{last.path}/{coords}/2/0_0.png")
        self._last = _tile(last.time, image, self._mask)
        self._frame = last
        return self._last

    def simulated(self) -> SimulatedRadar:
        return SimulatedRadar()
