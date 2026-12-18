"""PixelHub's bundled vector basemaps: Natural Earth (public domain) country polygons,
coastlines, lakes, islands, land borders and major places, simplified and quantised by
``scripts/build_basemap.py``.

Two scales: ``110m`` (about 30 KiB, whole-world and continental views) and ``50m``
(about 180 KiB, regional views). Loaded once, on first use. Coordinates are
(longitude, latitude) in degrees, as in the source; rings are not closed.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Literal

Scale = Literal["110m", "50m"]
Ring = tuple[tuple[float, float], ...]
MAGIC = b"PHBM"


@dataclass(frozen=True, slots=True)
class Place:
    name: str
    latitude: float
    longitude: float
    rank: int
    """Natural Earth scalerank: 0 is the most prominent."""


@dataclass(frozen=True, slots=True)
class Basemap:
    scale: str
    land: tuple[Ring, ...]
    """Country polygons (outer rings)."""
    coast: tuple[Ring, ...]
    borders: tuple[Ring, ...]
    """Land boundaries between countries (lines)."""
    places: tuple[Place, ...]
    """Most prominent first."""
    lakes: tuple[Ring, ...] = ()
    islands: tuple[Ring, ...] = ()
    """Interior rings of lake polygons. Older maps omit both water layers."""


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data, self.pos = data, 0

    def take(self, fmt: str) -> tuple[int | float, ...]:
        size = struct.calcsize(fmt)
        values = struct.unpack_from(fmt, self.data, self.pos)
        self.pos += size
        return values

    def bytes(self, n: int) -> bytes:
        out = self.data[self.pos : self.pos + n]
        self.pos += n
        return out

    def varint(self) -> int:
        shift = result = 0
        while True:
            byte = self.data[self.pos]
            self.pos += 1
            result |= (byte & 0x7F) << shift
            shift += 7
            if not byte & 0x80:
                return (result >> 1) ^ -(result & 1)


def decode(blob: bytes) -> Basemap:
    """Parse a basemap file (the format written by ``scripts/build_basemap.py``)."""
    r = _Reader(zlib.decompress(blob))
    if r.bytes(4) != MAGIC:
        raise ValueError("not a PixelHub basemap")
    _version, quantum = r.take("<Hd")
    (count,) = r.take("<B")
    layers: dict[str, tuple[Ring, ...]] = {}
    for _ in range(int(count)):
        (n,) = r.take("<B")
        name = r.bytes(int(n)).decode()
        (_size,) = r.take("<I")
        (rings,) = r.take("<I")
        out = []
        for _ in range(int(rings)):
            points = r.varint()
            x = y = 0
            ring = []
            for _ in range(points):
                x += r.varint()
                y += r.varint()
                ring.append((x * float(quantum), y * float(quantum)))
            out.append(tuple(ring))
        layers[name] = tuple(out)
    (n_places,) = r.take("<I")
    places = []
    for _ in range(int(n_places)):
        rank, length = r.take("<BB")
        name = r.bytes(int(length)).decode("utf-8", errors="replace")
        lon, lat = r.varint() * float(quantum), r.varint() * float(quantum)
        places.append(Place(name, lat, lon, int(rank)))
    return Basemap(
        "",
        layers.get("land", ()),
        layers.get("coast", ()),
        layers.get("borders", ()),
        tuple(places),
        layers.get("lakes", ()),
        layers.get("islands", ()),
    )


@cache
def basemap(scale: Scale = "110m") -> Basemap:
    """The bundled basemap at ``scale`` (decoded once)."""
    blob = resources.files("pixelhub.sdk").joinpath(f"data/basemap_{scale}.bin").read_bytes()
    found = decode(blob)
    return Basemap(
        scale, found.land, found.coast, found.borders, found.places, found.lakes, found.islands
    )
