from __future__ import annotations

import io
from datetime import datetime
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from pixelhub import __version__
from pixelhub.api import create_app
from pixelhub.api.frontend import DEFAULT_STATIC_DIR
from pixelhub.apps import BUILTIN_APPS
from pixelhub.clock import FixedClock
from pixelhub.registry import build_registry
from tests.fakes import FlakyApp
from tests.golden import assert_golden

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from pixelhub.config import Settings

FIXED = "2026-11-28T21:47:38+00:00"


@pytest.fixture
def static_dir(tmp_path: Path) -> Path:
    root = tmp_path / "static"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><title>PixelHub UI</title>", encoding="utf-8")
    (root / "assets" / "app.js").write_text("console.log('hi')", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("top secret", encoding="utf-8")
    return root


@pytest.fixture
def client(make_settings: Callable[..., Settings], static_dir: Path) -> Iterator[TestClient]:
    settings = make_settings(fixed_time=FIXED, apps={"clock": {"timezone": "Europe/London"}})
    with TestClient(create_app(settings, static_dir=static_dir)) as test_client:
        yield test_client


def test_health(client: TestClient) -> None:
    body = client.get("/api/health").json()
    assert body == {
        "status": "ok",
        "version": __version__,
        "apps": {
            "clock": {"status": "ok", "message": None},
            "testpattern": {"status": "ok", "message": None},
        },
        "problems": [],
    }


def test_apps(client: TestClient) -> None:
    apps = client.get("/api/apps").json()
    assert [a["manifest"]["id"] for a in apps] == ["clock", "testpattern"]
    clock = apps[0]
    assert clock["source"] == "builtin"
    assert clock["running"] is False
    assert clock["health"] == {"status": "ok", "message": None}
    assert clock["manifest"]["display_modes"] == ["matrix"]
    assert clock["manifest"]["frame_interval"] == 1.0
    assert clock["config_schema"]["properties"]["color"]["type"] == "string"
    assert clock["config_schema"]["properties"]["hour_format"]["enum"] == [12, 24]


def test_app_state(client: TestClient) -> None:
    assert client.get("/api/apps/clock/state").json() == {
        "app": "clock",
        "running": False,
        "state": {},
    }
    client.get("/api/display/frame.png")  # runs the app once (start + update)
    state = client.get("/api/apps/clock/state").json()["state"]
    assert state["time"] == "21:47"
    assert state["date"] == "SAT 28 NOV"
    assert client.get("/api/apps/nope/state").status_code == 404


def test_display(client: TestClient) -> None:
    assert client.get("/api/display").json() == {
        "width": 128,
        "height": 64,
        "brightness": 100,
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


def test_frame_png_unsupported_geometry(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(display={"width": 16, "height": 8})
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/display/frame.png")
    assert response.status_code == 422
    assert "at least 32x16" in response.json()["detail"]


def test_failing_app_reports_degraded_health(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(default_app="flaky")
    registry = build_registry(settings, [*BUILTIN_APPS, FlakyApp])
    app = create_app(settings, registry=registry, clock=FixedClock(datetime.fromisoformat(FIXED)))
    with TestClient(app) as client:
        assert client.get("/api/display/frame.png").status_code == 200
        body = client.get("/api/health").json()
    assert body["status"] == "degraded"
    assert body["apps"]["flaky"]["status"] == "degraded"
    assert "boom" in body["apps"]["flaky"]["message"]


@pytest.mark.parametrize("path", ["/", "/display/matrix", "/apps/clock/settings"])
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


def test_not_built_page(make_settings: Callable[..., Settings], tmp_path: Path) -> None:
    with TestClient(create_app(make_settings(), static_dir=tmp_path / "empty")) as client:
        response = client.get("/display/matrix")
    assert response.status_code == 503
    assert "make frontend-build" in response.text


def test_no_cors_headers(client: TestClient) -> None:
    response = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in response.headers


def test_default_static_dir_is_inside_package() -> None:
    assert DEFAULT_STATIC_DIR.parts[-3:] == ("pixelhub", "web", "static")
