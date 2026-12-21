"""Public endpoints, static UI serving and app-wide protections."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

import pytest
from PIL import Image

from pixelhub import __version__
from pixelhub.api.frontend import DEFAULT_STATIC_DIR
from pixelhub.apps import BUILTIN_APPS
from tests.apiclient import running
from tests.fakes import FlakyApp
from tests.golden import assert_golden

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig


@pytest.fixture
def static_dir(tmp_path: Path) -> Path:
    root = tmp_path / "static"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><title>PixelHub UI</title>", encoding="utf-8")
    (root / "assets" / "app.js").write_text("console.log('hi')", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("top secret", encoding="utf-8")
    return root


@pytest.fixture
def client(make_boot: Callable[..., BootConfig], static_dir: Path) -> Iterator[TestClient]:
    with running(make_boot(), static_dir=static_dir) as test_client:
        general = {"timezone": "Europe/London"}
        assert test_client.put("/api/settings/general", json=general).status_code == 200
        yield test_client


def test_health_is_trimmed_for_anonymous_callers(client: TestClient) -> None:
    full = client.get("/api/health").json()
    assert full == {
        "status": "ok",
        "version": __version__,
        "apps": {cls.manifest.id: {"status": "ok", "message": None} for cls in BUILTIN_APPS},
        "problems": [],
        "provider_errors": [],
    }
    client.cookies.clear()
    assert client.get("/api/health").json() == {"status": "ok", "version": __version__}


def test_display(client: TestClient) -> None:
    assert client.get("/api/display").json() == {
        "width": 128,
        "height": 64,
        "rotation": 0,
        "brightness": 100,
        "logical_width": 128,
        "logical_height": 64,
        "active_app": "clock",
        "protocol": 1,
    }


def test_frame_png(client: TestClient, tmp_path: Path) -> None:
    response = client.get("/api/display/frame.png")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "no-store"
    image = Image.open(io.BytesIO(response.content))
    assert image.size == (128, 64)
    assert_golden(image, "clock_128x64", tmp_path)

    pattern = Image.open(io.BytesIO(client.get("/api/display/frame.png?app=testpattern").content))
    assert_golden(pattern, "testpattern_bars_128x64", tmp_path)
    assert client.get("/api/display/frame.png?app=nope").status_code == 404
    assert client.get("/api/display/frame.png?app=alert").status_code == 404  # system app


def test_frame_png_in_panel_orientation(client: TestClient) -> None:
    settings = {"width": 128, "height": 64, "brightness": 100, "rotation": 90}
    assert client.put("/api/display/settings", json=settings).status_code == 200
    upright = Image.open(io.BytesIO(client.get("/api/display/frame.png").content))
    panel = client.get("/api/display/frame.png?orientation=panel").content
    assert upright.size == (64, 128)
    assert Image.open(io.BytesIO(panel)).size == (128, 64)


def test_display_runs_clock_before_optional_setup(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot(), logged_in=False) as client:
        assert client.get("/api/display").json()["active_app"] == "clock"
        image = Image.open(io.BytesIO(client.get("/api/display/frame.png").content))
        assert image.getbbox() is not None


def test_failing_app_reports_degraded_health(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot(), builtins=[*BUILTIN_APPS, FlakyApp]) as client:
        assert client.get("/api/display/frame.png?app=flaky").status_code == 200
        body = client.get("/api/health").json()
    assert body["status"] == "degraded"
    assert body["apps"]["flaky"]["status"] == "degraded"
    assert "boom" in body["apps"]["flaky"]["message"]


@pytest.mark.parametrize("path", ["/", "/display/matrix", "/apps/clock"])
def test_spa_fallback_serves_index(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 200
    assert "PixelHub UI" in response.text
    assert response.headers["cache-control"] == "no-cache"


def test_static_assets(client: TestClient) -> None:
    response = client.get("/assets/app.js")
    assert response.status_code == 200
    assert "console.log" in response.text
    assert client.get("/assets/missing.js").status_code == 404
    assert client.get("/api/unknown").status_code == 404
    assert client.get("/api").status_code == 404
    assert client.get("/ws/other").status_code == 404


def test_static_path_traversal_is_refused(client: TestClient) -> None:
    for path in ["/..%2fsecret.txt", "/assets/..%2f..%2fsecret.txt", "/%2e%2e/secret.txt"]:
        response = client.get(path)
        assert "top secret" not in response.text
    assert client.get("/assets/bad%00name.js").status_code == 404


def test_not_built_page(make_boot: Callable[..., BootConfig], tmp_path: Path) -> None:
    with running(make_boot(), logged_in=False, static_dir=tmp_path / "empty") as client:
        response = client.get("/display/matrix")
    assert response.status_code == 503
    assert "make frontend-build" in response.text


def test_no_cors_headers(client: TestClient) -> None:
    response = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in response.headers


def test_oversized_bodies_are_refused(client: TestClient) -> None:
    huge = b'{"password": "' + b"x" * (1024 * 1024) + b'"}'
    response = client.post(
        "/api/session", content=huge, headers={"content-type": "application/json"}
    )
    assert response.status_code == 413

    def chunks() -> Iterator[bytes]:
        yield huge  # no Content-Length: counted while streaming

    response = client.post(
        "/api/session", content=chunks(), headers={"content-type": "application/json"}
    )
    assert response.status_code == 413


def test_openapi_documents_management_api(client: TestClient) -> None:
    paths = client.get("/api/openapi.json").json()["paths"]
    for path in ["/api/setup", "/api/apps/{app_id}/config", "/api/automation", "/api/events"]:
        assert path in paths


def test_default_static_dir_is_inside_package() -> None:
    assert DEFAULT_STATIC_DIR.parts[-3:] == ("pixelhub", "web", "static")


def test_local_flasher_is_optional_and_never_serves_the_spa(
    static_dir: Path, make_boot: Callable[..., BootConfig]
) -> None:
    with running(make_boot(), static_dir=static_dir) as hub:
        assert not hub.get("/api/settings/network").json()["local_flasher"]
        assert hub.get("/flasher/").status_code == 404
    local = static_dir / "flasher"
    local.mkdir()
    (local / "index.html").write_text("USB installer")
    (local / "boards.json").write_text("{}")
    (local / "SHA256SUMS").write_text("checksum")
    with running(make_boot(), static_dir=static_dir) as hub:
        assert hub.get("/api/settings/network").json()["local_flasher"]
        assert hub.get("/flasher/").text == "USB installer"
        assert hub.get("/flasher/boards.json").json() == {}
        assert hub.get("/flasher/SHA256SUMS").text == "checksum"
        assert hub.get("/flasher/missing").status_code == 404
        assert hub.get("/flasher/boards.json").headers["cache-control"] == "no-cache"
