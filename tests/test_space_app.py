"""Space display contracts and fixed-time native views."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import httpx
import pytest
from pydantic import ValidationError

from pixelhub.apps.space import SpaceApp, SpaceConfig
from pixelhub.providers.space import AuroraProvider, LaunchProvider
from pixelhub.sdk import Location, Preferences, RenderProfile
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 12, 18, 18, 0, tzinfo=UTC)
PREFS = Preferences(timezone=UTC, location=Location("Tromso", 69.65, 18.96))


async def test_launch_feed_precision_and_stale_countdown() -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/2.3.0/launches/upcoming/"
        assert request.url.params["mode"] == "list"
        rows = [
            {
                "name": "Test | Payload",
                "status": {"abbrev": status},
                "net_precision": {"abbrev": precision},
                "net": (NOW + timedelta(minutes=mins)).isoformat(),
            }
            for mins, status, precision in [
                (-1, "Go", "MIN"),
                (60, "Go", "MIN"),
                (120, "TBD", "DAY"),
                (180, "Hold", "MIN"),
            ]
        ]
        return httpx.Response(200, json={"results": rows})

    source = LaunchProvider()
    assert source.min_request_interval is not None
    assert source.min_request_interval >= timedelta(minutes=4)
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        values = await source.fetch(client)
    app = SpaceApp(SpaceConfig())
    tester = AppTester(app, NOW, PREFS, data={source.id: values})
    await tester.start()
    state = app.state()
    assert state["remaining_minutes"] == 60
    assert len(state["launches"]) == 3
    assert state["launches"][1]["time"] is None
    assert state["launches"][2]["time"] is None
    tester.subscriptions[source.id].set(
        snapshot(values, NOW - timedelta(hours=3), stale_after=timedelta(minutes=30))
    )
    assert app.state()["stale"]
    assert app.state()["remaining_minutes"] is None


def grid_response() -> dict[str, object]:
    return {
        "Observation Time": NOW.isoformat(),
        "Forecast Time": (NOW + timedelta(minutes=35)).isoformat(),
        "Data Format": "[Longitude, Latitude, Aurora]",
        "coordinates": [[359, 55, 22], [0, -80, 0], [19, 70, 45]],
    }


async def test_aurora_shared_grid_nearest_point_missing_and_stale() -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/json/ovation_aurora_latest.json"
        assert not request.url.query
        return httpx.Response(200, json=grid_response())

    source = AuroraProvider()
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        data = await source.fetch(client)
    assert data.at(55, -1.01) == 22
    assert data.at(-80, 359.93) == 0
    assert data.at(-80, 3) is None
    for prefs, score in [(PREFS, 45), (Preferences(), None)]:
        app = SpaceApp(SpaceConfig(view="aurora"))
        tester = AppTester(app, NOW, prefs, data={source.id: data})
        await tester.start()
        assert app.state()["intensity"] == score
        assert app.state()["estimated"]
        later = SpaceApp(SpaceConfig(view="aurora"))
        await AppTester(later, NOW + timedelta(hours=8), prefs, data={source.id: data}).start()
        assert later.state()["stale"]
        assert later.state()["intensity"] is None


@pytest.mark.parametrize(
    "invalid", [[360, 0, 1], [-1, 0, 1], [10, 100, 1], [2, 3, -1], [0, 0, 300]]
)
async def test_invalid_aurora_grid_rejected(invalid: list[int]) -> None:
    def serve(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={**grid_response(), "coordinates": [invalid]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        with pytest.raises((ValueError, ValidationError)):
            await AuroraProvider().fetch(client)


@pytest.mark.parametrize("view", ["launches", "aurora", "solar"])
@pytest.mark.parametrize(
    ("w", "h", "profile"),
    [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (792, 272, RenderProfile.EINK),
        (272, 792, RenderProfile.EINK),
        (800, 480, RenderProfile.COLOUR),
        (240, 536, RenderProfile.COLOUR),
    ],
)
async def test_space_views(
    view: str, w: int, h: int, profile: RenderProfile, tmp_path: Path
) -> None:
    app = SpaceApp(SpaceConfig.model_validate({"view": view}))
    tester = AppTester(app, NOW, PREFS)
    await tester.start()
    (sub,) = tester.subscriptions.values()
    tester.render(w, h, profile=profile)
    sub.set(snapshot(sub.provider.simulated().sample(NOW), NOW, simulated=True))
    assert app.state()["simulated"]
    assert app.state()["view"] == view
    json.dumps(app.state(), allow_nan=False)
    image = tester.render(w, h, profile=profile).image
    if profile is RenderProfile.EINK:
        assert {c for _, c in image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
        assert app.next_change(tester.render_context(w, h, profile=profile)) == NOW + timedelta(
            minutes=1
        )
    assert_golden(image, f"space_{view}_{w}x{h}_{profile.value}", tmp_path)
    await tester.stop()
    assert sub.closed
