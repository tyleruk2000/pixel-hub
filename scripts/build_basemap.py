#!/usr/bin/env python3
"""Build PixelHub's bundled vector basemaps from Natural Earth (public domain).

Dev-time only: downloads the official GeoJSON files of the Natural Earth vector
repository (or reads them from ``--source``), simplifies every ring and line with
Douglas-Peucker, quantises coordinates and writes a compact zlib-compressed binary
to ``src/pixelhub/sdk/data/basemap_<scale>.bin`` (format: ``pixelhub.sdk.basemap``).

    uv run python scripts/build_basemap.py                  # 110m and 50m
    uv run python scripts/build_basemap.py --scale 110m --source ~/ne

Natural Earth terms (https://www.naturalearthdata.com/about/terms-of-use/): all
versions of the raster and vector data are in the public domain; no permission or
credit is needed. Recorded in docs/credits.md.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
import urllib.request
import zlib
from pathlib import Path
from typing import Any

REPO = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
OUT = Path(__file__).resolve().parent.parent / "src" / "pixelhub" / "sdk" / "data"
MAGIC = b"PHBM"
VERSION = 1
LAYERS = {
    # layer: (file stem, kind)
    "land": ("admin_0_countries", "polygon"),
    "lakes": ("lakes", "polygon"),
    "islands": ("lakes", "interior"),
    "coast": ("coastline", "line"),
    "borders": ("admin_0_boundary_lines_land", "line"),
}
PLACES = "populated_places_simple"
SETTINGS = {
    # scale: (quantum in degrees, Douglas-Peucker tolerance in degrees, max place rank)
    "110m": (0.01, 0.08, 3),
    "50m": (0.005, 0.03, 5),
}

Point = tuple[float, float]


def load(source: Path | None, scale: str, stem: str) -> dict[str, Any]:
    name = f"ne_{scale}_{stem}.geojson"
    if source is not None:
        data: dict[str, Any] = json.loads((source / name).read_text(encoding="utf-8"))
        return data
    with urllib.request.urlopen(REPO + name, timeout=120) as response:  # noqa: S310 - fixed https URL
        loaded: dict[str, Any] = json.loads(response.read())
        return loaded


def simplify(points: list[Point], tolerance: float) -> list[Point]:
    """Douglas-Peucker (iterative), keeping the end points."""
    if len(points) < 3:  # noqa: PLR2004
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = points[a], points[b]
        dx, dy = bx - ax, by - ay
        norm = math.hypot(dx, dy)
        best, index = 0.0, -1
        for i in range(a + 1, b):
            px, py = points[i]
            if norm == 0:
                d = math.hypot(px - ax, py - ay)
            else:
                d = abs(dy * px - dx * py + bx * ay - by * ax) / norm
            if d > best:
                best, index = d, i
        if best > tolerance and index > 0:
            keep[index] = True
            stack += [(a, index), (index, b)]
    return [p for p, k in zip(points, keep, strict=True) if k]


def rings(feature: dict[str, Any], kind: str) -> list[list[Point]]:
    geometry = feature.get("geometry") or {}
    kind_name = geometry.get("type")
    coords = geometry.get("coordinates") or []
    if kind in {"polygon", "interior"}:
        polygons = (
            [coords] if kind_name == "Polygon" else coords if kind_name == "MultiPolygon" else []
        )
        return [
            [(x, y) for x, y, *_ in ring]
            for polygon in polygons
            for ring in (polygon[1:] if kind == "interior" else polygon[:1])
        ]
    lines = (
        [coords] if kind_name == "LineString" else coords if kind_name == "MultiLineString" else []
    )
    return [[(x, y) for x, y, *_ in line] for line in lines]


def varint(value: int) -> bytes:
    zig = (value << 1) ^ (value >> 63)
    out = bytearray()
    while True:
        byte = zig & 0x7F
        zig >>= 7
        if zig:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def encode_rings(items: list[list[Point]], quantum: float, *, closed: bool) -> bytes:
    out = bytearray(struct.pack("<I", len(items)))
    for ring in items:
        q = [(round(x / quantum), round(y / quantum)) for x, y in ring]
        deduped = [q[0]] + [p for i, p in enumerate(q[1:], 1) if p != q[i - 1]]
        if closed and len(deduped) > 1 and deduped[0] == deduped[-1]:
            deduped.pop()
        out += varint(len(deduped))
        px = py = 0
        for x, y in deduped:
            out += varint(x - px) + varint(y - py)
            px, py = x, y
    return bytes(out)


def build(scale: str, source: Path | None) -> bytes:
    quantum, tolerance, max_rank = SETTINGS[scale]
    body = bytearray(MAGIC + struct.pack("<Hd", VERSION, quantum))
    body += struct.pack("<B", len(LAYERS))
    # Lakes and their island rings come from one file. Country interior rings
    # describe political enclaves, so never erase those as if they were water.
    previous = ""
    data: dict[str, Any] = {}
    for layer, (stem, kind) in LAYERS.items():
        if previous != stem:
            data = load(source, scale, stem)
            previous = stem
        # Keep major lakes and their islands within the browser map payload budget.
        lakes = stem == "lakes" and scale == "50m"
        items = []
        for feature in data["features"]:
            if lakes and (feature.get("properties") or {}).get("min_zoom", 0) > 2:  # noqa: PLR2004
                continue
            for ring in rings(feature, kind):
                small = simplify(ring, 0.065 if lakes else tolerance)
                if len(small) >= (4 if kind != "line" else 2):
                    items.append(small)
        encoded = encode_rings(items, quantum, closed=kind != "line")
        name = layer.encode()
        body += struct.pack("<B", len(name)) + name + struct.pack("<I", len(encoded)) + encoded
    places = []
    for feature in load(source, scale, PLACES)["features"]:
        props = feature["properties"]
        rank = int(props.get("scalerank", 99))
        if rank <= max_rank:
            lon, lat = feature["geometry"]["coordinates"][:2]
            places.append(
                (rank, -int(props.get("pop_max") or 0), str(props.get("name", "")), lat, lon)
            )
    places.sort()
    blob = bytearray(struct.pack("<I", len(places)))
    for rank, _, label, lat, lon in places:
        text = label.encode("utf-8")[:60]
        blob += (
            struct.pack("<BB", rank, len(text))
            + text
            + varint(round(lon / quantum))
            + varint(round(lat / quantum))
        )
    body += blob
    return zlib.compress(bytes(body), 9)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scale", choices=sorted(SETTINGS), action="append")
    parser.add_argument("--source", type=Path, help="directory with the ne_*.geojson files")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    for scale in args.scale or ["110m", "50m"]:
        data = build(scale, args.source)
        path = args.out / f"basemap_{scale}.bin"
        path.write_bytes(data)
        print(f"wrote {path} ({len(data) / 1024:.0f} KiB)")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())
