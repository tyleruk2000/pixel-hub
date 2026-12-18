"""Only explicit local player metadata and an optional owner pixel cover."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from pixelhub.apps.music import MusicApp, MusicConfig
from pixelhub.apps.music.model import Cover
from pixelhub.integrations.custom.push import PushFeed, PushIn, normalise
from pixelhub.integrations.custom.webhooks import WebhookStore
from pixelhub.integrations.settings import PushSource
from pixelhub.sdk import RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester
from tests.golden import assert_golden
from tests.integrations.tiles_helpers import SourceTester

NOW = datetime(2026, 12, 18, 12, tzinfo=UTC)
ENTITY = "media_player.studio"
HA = {
    "state": "playing",
    "attributes": {
        "media_title": "High Tide",
        "media_artist": "Paper Atlas",
        "media_album_name": "Sea Glass",
        "media_position": 0,
        "media_duration": 208,
        "entity_picture": "/api/media_player_proxy/player?token=private",
        "device_id": "private",
    },
}
PIXELS = {
    "palette": ["#181c34", "#fcca56", "#f46c55", "#80e3d0"],
    "rows": [
        "00000000",
        "00011000",
        "00111100",
        "00111100",
        "22200222",
        "32222223",
        "03333330",
        "00000000",
    ],
}
TRACK = {
    "status": "paused",
    "title": "High Tide",
    "artist": "Paper Atlas",
    "album": "Sea Glass",
    "position_s": 61,
    "duration_s": 208,
    "cover": PIXELS,
}


async def pushed(track: dict[str, Any]) -> AppTester:
    app = MusicApp(MusicConfig(source="push", push_key="stereo"))
    push = normalise(PushIn(data=track, ttl=45), NOW)
    tester = AppTester(app, NOW, data={"push": push})
    feed = PushFeed(WebhookStore(lambda: NOW), PushSource(id="stereo", name="Stereo"))
    await app.start(replace(tester.context(), _resolve_source=lambda _: feed))
    await app.update(UpdateContext(NOW, lambda: None))
    return tester


async def test_ha_play_pause_idle_unavailable_and_stale() -> None:
    app = MusicApp(MusicConfig(entity=ENTITY))
    key = "ha:" + ENTITY
    tester = SourceTester(app, NOW, data={key: HA})
    await tester.start()
    state = app.state()
    assert state["title"] == "High Tide"
    assert state["position_s"] == 0
    assert state["duration_s"] == 208
    assert "private" not in json.dumps(state)
    for mode in ("paused", "buffering", "idle", "off", "unavailable", "unknown"):
        tester.set(key, HA | {"state": mode})
        await app.update(UpdateContext(NOW, lambda: None))
        assert app.state()["title"] == ("High Tide" if mode in {"paused", "buffering"} else None)
    tester.set(key, HA)
    await app.update(UpdateContext(NOW + timedelta(hours=1), lambda: None))
    assert app.state()["title"] is None
    await tester.stop()
    assert tester.by_key[key].closed


async def test_scoped_cover_and_expiry() -> None:
    tester = await pushed(TRACK)
    state = tester.app.state()
    assert state["status"] == "paused"
    assert state["has_cover"]
    assert "palette" not in json.dumps(state)
    assert "stereo" not in json.dumps(state)
    await tester.app.update(UpdateContext(NOW + timedelta(seconds=45), lambda: None))
    assert tester.app.state()["title"] is None
    assert not tester.app.state()["has_cover"]
    await tester.stop()


@pytest.mark.parametrize(
    "bad",
    [
        {"status": "gone"},
        {"position_s": 400},
        {"duration_s": True},
        {"position_s": -1},
        {"title": "file:///private/song"},
        {"cover": "https://invalid.example/artwork.jpg"},
        {"auth": "private"},
    ],
)
async def test_bad_push_does_not_expose_metadata(bad: dict[str, object]) -> None:
    tester = await pushed(TRACK | bad)
    assert tester.app.state()["title"] is None


def test_cover_palette_and_source_validation() -> None:
    for bad in [
        PIXELS | {"palette": ["#000000"]},
        PIXELS | {"rows": ["0" * 33] * 33},
        PIXELS | {"rows": ["00", "0"]},
        PIXELS | {"palette": ["http://invalid.example"]},
    ]:
        with pytest.raises(ValidationError):
            Cover.model_validate(bad)
    with pytest.raises(ValidationError):
        MusicConfig(source="push")
    with pytest.raises(ValidationError):
        MusicConfig(entity="sensor.studio")


@pytest.mark.parametrize(
    ("width", "height", "profile"),
    [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (296, 128, RenderProfile.EINK),
        (128, 296, RenderProfile.EINK),
        (792, 272, RenderProfile.EINK),
        (272, 792, RenderProfile.EINK),
        (800, 480, RenderProfile.COLOUR),
        (240, 536, RenderProfile.COLOUR),
    ],
)
@pytest.mark.parametrize("cover", [True, False])
async def test_golden(
    width: int, height: int, profile: RenderProfile, cover: bool, tmp_path: Path
) -> None:
    if cover:
        tester = await pushed(TRACK)
    else:
        tester = AppTester(MusicApp(MusicConfig(source="simulated")), NOW)
        await tester.start()
        assert tester.app.state()["simulated"]
    image = tester.render(width, height, profile=profile).image
    if profile is RenderProfile.EINK:
        assert {color for _, color in image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
    style = "cover" if cover else "record"
    assert_golden(image, f"music_{width}x{height}_{profile.value}_{style}", tmp_path)
