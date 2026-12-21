"""Compact browser representations of the bundled Natural Earth basemaps."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
from functools import lru_cache
from typing import TYPE_CHECKING, Literal

from pixelhub.sdk.basemap import basemap

if TYPE_CHECKING:
    from pixelhub.sdk.basemap import Ring, Scale

Encoding = Literal["gzip", "identity"]
_QVALUE = re.compile(r"q=(0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)", re.IGNORECASE)
_ETAG = re.compile(r'(?:W/)?"[^"\r\n]*"')


def _coordinates(rings: tuple[Ring, ...]) -> list[list[tuple[float, float]]]:
    # The source is quantised to 0.01° or 0.005°. Trim floating-point noise.
    return [[(round(lon, 3), round(lat, 3)) for lon, lat in ring] for ring in rings]


@lru_cache(maxsize=2)
def _json_bytes(scale: Scale) -> bytes:
    data = basemap(scale)
    return json.dumps(
        {
            "scale": scale,
            "land": _coordinates(data.land),
            "lakes": _coordinates(data.lakes),
            "islands": _coordinates(data.islands),
            "coast": _coordinates(data.coast),
            "borders": _coordinates(data.borders),
            "places": [
                (place.name, round(place.longitude, 3), round(place.latitude, 3), place.rank)
                for place in data.places
            ],
        },
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode()


@lru_cache(maxsize=4)
def basemap_representation(scale: Scale, encoding: Encoding) -> tuple[bytes, str]:
    """Return cached body bytes and a validator for the selected encoding."""
    body = _json_bytes(scale)
    if encoding == "gzip":
        body = gzip.compress(body, compresslevel=6, mtime=0)
    return body, f'"{hashlib.sha256(body).hexdigest()}"'


def choose_encoding(accept_encoding: str) -> Encoding | None:
    """Negotiate gzip, falling back to identity when the client allows it."""
    weights: dict[str, float] = {}
    for item in accept_encoding.split(","):
        name, separator, parameter = item.strip().lower().partition(";")
        name = name.strip()
        if name == "x-gzip":
            name = "gzip"
        if name in {"gzip", "identity", "*"}:
            match = _QVALUE.fullmatch(parameter.strip())
            weight = float(match[1]) if match else 0.0 if separator else 1.0
            weights[name] = max(weights.get(name, 0.0), weight)
    wildcard = weights.get("*")
    compressed = weights.get("gzip", wildcard or 0.0)
    if compressed > 0 and compressed >= weights.get("identity", 0.0):
        return "gzip"
    identity = weights.get("identity", 0.0 if wildcard == 0 else 1.0)
    return "identity" if identity > 0 else None


def matches_etag(if_none_match: str, etag: str) -> bool:
    """If-None-Match uses weak comparison for GET."""
    return if_none_match.strip() == "*" or any(
        candidate.removeprefix("W/") == etag for candidate in _ETAG.findall(if_none_match)
    )
