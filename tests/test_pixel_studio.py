from __future__ import annotations

import base64
import io
from typing import TYPE_CHECKING

import pytest
from PIL import Image

from pixelhub.api.routes.studio import movie
from pixelhub.apps.pixel_studio import PixelStudioApp, StudioConfig, decode, poster
from pixelhub.sdk import RenderProfile
from pixelhub.sdk.testing import AppTester
from tests.apiclient import running
from tests.golden import assert_golden
from tests.test_app_catalogue import SCREENS
from tests.test_data_apps import NOW
from tests.test_hires_apps import assert_paper

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pixelhub.config import BootConfig


def gif() -> bytes:
    stream = io.BytesIO()
    Image.new("RGB", (16, 8), "red").save(
        stream,
        format="GIF",
        save_all=True,
        append_images=[Image.new("RGB", (16, 8), "blue")],
        duration=[100, 200],
    )
    return stream.getvalue()


def test_timing_and_conversion() -> None:
    clip = decode(gif())
    assert [clip.index(ms) for ms in (0, 99, 100, 299, 300)] == [0, 0, 1, 1, 0]
    for style in ("original", "arcade", "amber", "handheld", "ice"):
        assert poster(
            clip.frames[0], StudioConfig(style=style, fit="fill"), (64, 32), paper=False
        ).size == (64, 32)
    with pytest.raises(ValueError, match="valid PNG"):
        decode(b"not an image")


def test_local_library(make_boot: Callable[..., BootConfig]) -> None:
    boot = make_boot()
    path = "/api/studio/media"
    with running(boot) as client:
        assert client.get(path).json() == []
        assert client.post(path, json={"image": "YQ==", "name": "broken"}).status_code == 422
        result = client.post(
            path, json={"image": base64.b64encode(gif()).decode(), "name": "Signal"}
        )
        assert result.status_code == 201
        key = result.json()["id"]
        assert result.json()["frames"] == 2
        assert client.get(f"{path}/{key}?style=ice").content.startswith(b"GIF")
        assert client.get(f"{path}/{key}?style=bad").status_code == 422
        assert (
            client.put("/api/apps/pixel_studio/config", json={"config": {"asset": key}}).status_code
            == 200
        )
    with running(boot) as client:
        assert client.get(path).json() == [result.json()]
        assert (
            client.delete(f"{path}/{key}", headers={"Content-Type": "application/json"}).status_code
            == 200
        )
        assert client.get(f"{path}/{key}").status_code == 404
        assert client.get(path).json() == []


@pytest.mark.parametrize(("width", "height", "profile"), SCREENS)
async def test_studio_art(tmp_path: Path, width: int, height: int, profile: RenderProfile) -> None:
    app = AppTester(PixelStudioApp(StudioConfig()), NOW)
    await app.start()
    image = app.render(width, height, profile=profile).image
    if profile == RenderProfile.EINK:
        assert_paper(image)
    assert_golden(image, f"studio_{width}x{height}", tmp_path)
    await app.stop()


def test_long_export_delay() -> None:
    frame = Image.new("RGB", (32, 16), "teal")
    response = movie([frame, frame], [400000, 400000])
    with Image.open(io.BytesIO(bytes(response.body))) as result:
        assert result.info["duration"] == 655350


async def test_crystal_paper_can_choose_still() -> None:
    frames = []
    for still in [1, 12]:
        t = AppTester(PixelStudioApp(StudioConfig(still=still)), NOW)
        await t.start()
        frames.append(t.render(792, 272, profile=RenderProfile.EINK).image.tobytes())
        await t.stop()
    assert frames[0] != frames[1]


def test_scoped_gallery_and_deleted_art(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        for path in [
            "pets/cat",
            "aquarium/reef",
            "worlds/island?layer=airship&lighting=night&atmosphere=snow",
        ]:
            url = "/api/studio/" + path
            assert client.get(url).content.startswith(b"\x89PNG")
            assert client.get(
                url + ("&" if "?" in url else "?") + "moving=true"
            ).content.startswith(b"GIF")
        path = "/api/studio/media"
        key = client.post(
            path, json={"image": base64.b64encode(gif()).decode(), "name": "Lamp"}
        ).json()["id"]
        assert (
            client.put(
                "/api/apps/pixel_studio/config", json={"config": {"asset": key, "fit": "fill"}}
            ).status_code
            == 200
        )
        url = "/api/display/frame.png?app=pixel_studio"
        img = Image.open(io.BytesIO(client.get(url).content))
        assert img.getpixel((1, 1)) in ((255, 0, 0), (0, 0, 255))
        assert client.request("DELETE", path + "/" + key, json={}).is_success
        assert not client.request("DELETE", path + "/" + key, json={}).is_success
        assert client.get("/api/studio/valley/main").json()["simulated"]
