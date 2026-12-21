"""Offline service responses, source isolation and native entertainment displays."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import httpx
import pytest

from pixelhub.apps.entertainment import GamingApp, MediaCentreApp, PcTelemetryApp
from pixelhub.apps.entertainment.providers import MediaServer, SteamPlayer
from pixelhub.integrations.custom.push import PushFeed, PushIn, normalise
from pixelhub.integrations.custom.webhooks import WebhookStore
from pixelhub.integrations.settings import PushSource
from pixelhub.sdk import RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester, snapshot
from tests.fakes import T0
from tests.golden import assert_golden
from tests.test_hires_apps import assert_paper

if TYPE_CHECKING:
    from pathlib import Path

    from pixelhub.sdk import AppPlugin


@pytest.mark.parametrize("app_type", [GamingApp, MediaCentreApp, PcTelemetryApp])
@pytest.mark.parametrize(
    ("width", "height", "profile"),
    [
        (64, 32, RenderProfile.MATRIX),
        (128, 64, RenderProfile.MATRIX),
        (240, 536, RenderProfile.COLOUR),
        (800, 480, RenderProfile.COLOUR),
        (296, 128, RenderProfile.EINK),
        (128, 296, RenderProfile.EINK),
        (792, 272, RenderProfile.EINK),
        (272, 792, RenderProfile.EINK),
    ],
)
async def test_entertainment_displays(
    app_type: type[AppPlugin[Any]], width: int, height: int, profile: RenderProfile, tmp_path: Path
) -> None:
    app = app_type(app_type.Config())
    tester = AppTester(app, T0)
    await tester.start()
    image = tester.render(width, height, profile=profile).image
    assert app.state()["simulated"]
    if profile == RenderProfile.EINK:
        assert_paper(image)
    assert_golden(image, f"{app.manifest.id}_{width}x{height}_{profile.value}", tmp_path)
    await tester.stop()


async def resolve(_host: str, _port: int) -> list[str]:
    return ["8.8.8.8"]


async def test_steam_only_requested_profiles_and_public_fields() -> None:
    player, friend = "70000000000000001", "70000000000000002"

    def serve(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-webapi-key"] == "demo-key"
        assert request.headers["host"] == "api.steampowered.com"
        if "GetPlayerSummaries" in request.url.path:
            assert request.url.params["steamids"] == f"{player},{friend}"
            return httpx.Response(
                200,
                json={
                    "response": {
                        "players": [
                            {
                                "steamid": player,
                                "gameid": "12",
                                "gameextrainfo": "Waves",
                                "personaname": "private",
                            },
                            {"steamid": friend, "personastate": 1},
                        ]
                    }
                },
            )
        if "GetRecentlyPlayedGames" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "response": {"games": [{"appid": 12, "name": "Waves", "playtime_forever": 171}]}
                },
            )
        assert "GetPlayerAchievements" in request.url.path
        return httpx.Response(
            200,
            json={
                "playerstats": {"success": True, "achievements": [{"achieved": 1}, {"achieved": 0}]}
            },
        )

    provider = SteamPlayer(
        "demo-key", player, friend, resolver=resolve, inner=httpx.MockTransport(serve)
    )
    async with httpx.AsyncClient() as client:
        result = await provider.fetch(client)
    assert isinstance(result, dict)
    assert result["game"] == "Waves"
    assert result["minutes"] == 171
    assert result["friends_online"] == 1
    assert result["unlocked"] == 1
    assert result["achievements"] == 2
    for secret in (player, friend, "demo-key", "private"):
        assert secret not in str(provider.key) + json.dumps(result)


@pytest.mark.parametrize("source", ["plex", "jellyfin"])
async def test_media_progress_ignores_other_session_metadata(source: str) -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        assert request.url.path.startswith("/base/")
        assert "demo-token" not in str(request.url)
        if source == "plex":
            assert request.headers["X-Plex-Token"] == "demo-token"
            assert request.url.path.endswith("/status/sessions")
            return httpx.Response(
                200,
                json={
                    "MediaContainer": {
                        "Metadata": [
                            {
                                "title": "Waves",
                                "viewOffset": 91000,
                                "duration": 600000,
                                "Player": {"state": "paused"},
                                "User": {"title": "private"},
                            }
                        ]
                    }
                },
            )
        assert 'Token="demo-token"' in request.headers["authorization"]
        assert request.url.path.endswith("/Sessions")
        return httpx.Response(
            200,
            json=[
                {
                    "UserName": "private",
                    "NowPlayingItem": {"Name": "Waves", "RunTimeTicks": 6000000000},
                    "PlayState": {"PositionTicks": 910000000, "IsPaused": True},
                }
            ],
        )

    provider = MediaServer(
        source,
        "https://server.example/base|demo-token",
        resolver=resolve,
        inner=httpx.MockTransport(serve),
    )
    async with httpx.AsyncClient() as client:
        result = await provider.fetch(client)
    assert isinstance(result, dict)
    assert result["position_s"] == 91
    assert result["duration_s"] == 600
    assert result["status"] == "paused"
    for secret in ("server.example", "private", "demo-token"):
        assert secret not in str(provider.key) + json.dumps(result)


@pytest.mark.parametrize(
    "origin", ["https://example.test", "http://example.test", "https://127.0.0.1"]
)
async def test_media_refuses_redirects_plaintext_and_private_by_default(origin: str) -> None:
    requests = []

    def serve(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(302, headers={"Location": "https://elsewhere.example"})

    provider = MediaServer(
        "plex", origin + "|demo-token", resolver=resolve, inner=httpx.MockTransport(serve)
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(ValueError, match="Media server"):
            await provider.fetch(client)
    assert len(requests) == int(origin == "https://example.test")


async def test_telemetry_push_expires_and_drops_unknown_fields() -> None:
    app = PcTelemetryApp(PcTelemetryApp.Config(source="push", push_key="pc"))
    push = normalise(
        PushIn(data={"fps": 60, "gpu_percent": 72, "cpu_c": 59, "name": "private"}, ttl=45), T0
    )
    tester = AppTester(app, T0, data={"push": push})
    feed = PushFeed(WebhookStore(lambda: T0), PushSource(id="pc", name="PC"))
    await app.start(replace(tester.context(), _resolve_source=lambda _: feed))
    await app.update(UpdateContext(T0, lambda: None))
    assert app.state()["fps"] == 60
    assert app.state()["gpu_percent"] == 72
    assert "private" not in str(app.state())
    await app.update(UpdateContext(T0 + timedelta(seconds=45), lambda: None))
    assert app.state().get("fps") is None
    await tester.stop()
    assert tester.subscriptions["push"].closed


async def test_host_never_invents_gpu_or_fps() -> None:
    app = PcTelemetryApp(PcTelemetryApp.Config(source="host"))
    tester = AppTester(
        app, T0, data={"host-metrics": snapshot({"cpu_percent": 5, "memory_percent": 0}, T0)}
    )
    await tester.start()
    assert app.state()["memory_percent"] == 0
    assert app.state().get("fps") is None
    assert app.state().get("gpu_percent") is None
    await tester.stop()


@pytest.mark.parametrize(
    ("app", "notice"),
    [
        (GamingApp(GamingApp.Config(source="steam")), "Set Steam keys"),
        (MediaCentreApp(MediaCentreApp.Config(source="jellyfin")), "Set Jellyfin key"),
        (PcTelemetryApp(PcTelemetryApp.Config(source="push")), "Set push key"),
    ],
)
async def test_missing_credentials_do_not_silently_switch_to_a_demo(
    app: AppPlugin[Any], notice: str
) -> None:
    tester = AppTester(app, T0)
    await tester.start()
    assert app.state()["notice"] == notice
    assert not app.state()["simulated"]
    assert not tester.subscriptions
    for profile in RenderProfile.MATRIX, RenderProfile.COLOUR, RenderProfile.EINK:
        tester.render(128, 64, profile=profile)
    await tester.stop()


async def test_recent_jellyfin_additions_use_the_selected_library_and_only_keep_titles() -> None:
    user = "00000000-0000-0000-0000-000000000001"

    def serve(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/Items/Latest"
        assert request.url.params["userId"] == user
        assert request.url.params["limit"] == "3"
        return httpx.Response(200, json=[{"Name": "Fjord", "Path": "private"}, {"Name": "Weather"}])

    provider = MediaServer(
        "jellyfin",
        "https://server.example|demo-token",
        user=user,
        resolver=resolve,
        inner=httpx.MockTransport(serve),
    )
    async with httpx.AsyncClient() as client:
        result = await provider.fetch(client)
    assert isinstance(result, dict)
    assert result["recent"] == ["Fjord", "Weather"]
    assert "private" not in str(result)
    assert user not in str(provider.key)


async def test_stale_sessions_are_removed_and_plex_client_id_survives_restarts() -> None:
    app = MediaCentreApp(MediaCentreApp.Config(source="plex"))
    config = {"plex_connection": "https://server.example|dummy"}
    data = snapshot({"title": "Ice", "status": "playing"}, T0, stale_after=timedelta(seconds=90))
    tester = AppTester(app, T0, secrets=config, data={"media-server": data})
    await tester.start()
    client_id = tester.storage.get("plex_client")
    assert client_id
    assert app.state()["title"] == "Ice"
    await app.update(UpdateContext(T0 + timedelta(seconds=91), lambda: None))
    assert app.state()["stale"]
    assert "Ice" not in str(app.state())
    await tester.stop()
    await tester.start()
    assert tester.storage.get("plex_client") == client_id
    await tester.stop()
