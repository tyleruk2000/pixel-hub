"""Offline laptop previews have no connection to the owner's displays or settings."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

from PIL import Image

from pixelhub.apps import BUILTIN_APPS
from tests.apiclient import running

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.config import BootConfig


def test_offline_previews_before_setup(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot(), logged_in=False) as client:
        url = "/api/apps/uk_rail/sample/lcd-800x480"
        assert client.get(url).status_code == 401
        assert client.post("/api/session", json={}).json()["setup_required"]
        targets = client.get("/api/targets").json()
        rail = client.get("/api/apps/uk_rail").json()
        for app in BUILTIN_APPS:
            response = client.get(f"/api/apps/{app.manifest.id}/sample/lcd-800x480")
            assert response.status_code == 200, app.manifest.id
            assert response.headers["content-type"] == "image/png"
            assert Image.open(io.BytesIO(response.content)).size == (800, 480)
        for profile in ("led-64x32", "led-128x64", "amoled-240x536", "eink-792x272"):
            sample = client.get(f"/api/apps/uk_rail/sample/{profile}")
            assert Image.open(io.BytesIO(sample.content)).size == tuple(
                map(int, profile.split("-")[1].split("x"))
            )
        assert client.get("/api/apps/uk_rail/sample/lcd-9999x9999").status_code == 404
        assert client.get("/api/apps/unknown/sample/lcd-800x480").status_code == 404
        assert client.get("/api/targets").json() == targets
        assert client.get("/api/apps/uk_rail").json() == rail
        assert client.post("/api/session", json={}).json()["setup_required"]
