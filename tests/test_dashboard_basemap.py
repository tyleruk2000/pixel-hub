"""The bundled basemap is available to unsigned dashboard viewers."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.apiclient import running

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig


BASEMAP_URL = "/api/dashboards/basemap"


@pytest.fixture
def anonymous(make_boot: Callable[..., BootConfig]) -> Iterator[TestClient]:
    with running(make_boot(), logged_in=False) as client:
        yield client


@pytest.mark.parametrize(("scale", "max_size"), [("110m", 240_000), ("50m", 1_250_000)])
def test_anonymous_bundled_basemap(anonymous: TestClient, scale: str, max_size: int) -> None:
    assert anonymous.get("/api/dashboards").status_code == 401
    response = anonymous.get(f"{BASEMAP_URL}/{scale}", headers={"Accept-Encoding": ""})
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.headers["cache-control"].startswith("public, max-age=")
    assert response.headers["vary"].lower() == "accept-encoding"
    assert len(response.content) < max_size
    data = response.json()
    assert data["scale"] == scale
    assert {"coast", "land", "borders", "places"} <= data.keys()
    for layer in ("coast", "land", "borders"):
        assert len(data[layer]) > 100
        assert all(
            -180 <= lon <= 180 and -90 <= lat <= 90 for line in data[layer] for lon, lat in line
        )
    assert len(data["lakes"]) > 10
    assert bool(data["islands"]) == (scale == "50m")
    assert any(place[0] == "London" for place in data["places"])


def test_invalid_basemap_scale(anonymous: TestClient) -> None:
    response = anonymous.get(f"{BASEMAP_URL}/10m")
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("accepted", "encoding", "code"),
    [
        ("", None, 200),
        ("br, GZip;q=0.6", "gzip", 200),
        ("gzip;q=0, *;q=0.7", None, 200),
        ("br;q=0.9, *;q=0.6", "gzip", 200),
        ("gzip;q=0.5, identity;q=0.8", None, 200),
        ("*;q=0, gzip;q=0.5", "gzip", 200),
        ("*;q=0, identity;q=0.5", None, 200),
        ("gzip;q=0, identity;q=0", None, 406),
        ("gzip;q=NaN", None, 200),
        ("br", None, 200),
    ],
)
def test_basemap_content_negotiation(
    anonymous: TestClient, accepted: str, encoding: str | None, code: int
) -> None:
    response = anonymous.get(f"{BASEMAP_URL}/110m", headers={"Accept-Encoding": accepted})
    assert response.status_code == code
    assert response.headers.get("content-encoding") == encoding
    assert response.headers["vary"].lower() == "accept-encoding"
    if encoding == "gzip":
        assert int(response.headers["content-length"]) < 90_000
        assert response.json()["scale"] == "110m"


def test_basemap_revalidates_the_selected_representation(anonymous: TestClient) -> None:
    url = f"{BASEMAP_URL}/110m"
    plain = anonymous.get(url, headers={"Accept-Encoding": "identity"})
    encoded = anonymous.get(url, headers={"Accept-Encoding": "gzip"})
    assert plain.content == encoded.content
    assert plain.headers["etag"] != encoded.headers["etag"]

    gzip_headers = {"Accept-Encoding": "gzip"}
    mismatched = anonymous.get(
        url, headers={**gzip_headers, "If-None-Match": plain.headers["etag"]}
    )
    assert mismatched.status_code == 200

    for candidate in (f'"a,b", W/{encoded.headers["etag"]}', "*"):
        cached = anonymous.get(url, headers={**gzip_headers, "If-None-Match": candidate})
        assert cached.status_code == 304
        assert cached.content == b""
        for header in ("etag", "vary", "cache-control"):
            assert cached.headers[header] == encoded.headers[header]


@pytest.mark.parametrize("face", ["regular", "semibold"])
def test_dashboard_font_is_public_and_cacheable(anonymous: TestClient, face: str) -> None:
    response = anonymous.get(f"/api/dashboards/fonts/plex-sans-{face}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "font/ttf"
    assert response.headers["cache-control"].startswith("public, max-age=")
    assert response.content.startswith(b"\x00\x01\x00\x00")
    assert anonymous.get("/api/dashboards/fonts/other").status_code == 422
