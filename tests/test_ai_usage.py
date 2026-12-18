"""Only real, fresh, distinct push samples can drive forecasts and events."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import ValidationError

from pixelhub.apps.ai_usage import AIUsageApp, AIUsageConfig
from pixelhub.apps.ai_usage.model import Usage, hourly_rate
from pixelhub.integrations.custom.push import PushFeed, PushIn, normalise
from pixelhub.integrations.custom.webhooks import WebhookStore
from pixelhub.integrations.settings import PushSource
from pixelhub.sdk import RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester, snapshot
from tests.apiclient import running
from tests.fakes import FakeClock
from tests.golden import assert_golden

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pixelhub.config import BootConfig

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
WINDOW = {"start": "2026-12-01T00:00:00Z", "end": "2027-01-01T00:00:00Z"}


def data(used: float = 8, **kw: Any) -> dict[str, Any]:
    return {"provider": "Lab", "window": WINDOW, "unit": "USD", "used": used, "limit": 20, **kw}


def test_validates_units_limits_and_windows() -> None:
    assert Usage.model_validate(
        data(window={"start": WINDOW["start"], "resets_at": WINDOW["end"]})
    ).window
    for extra in (
        {"used": -1},
        {"limit": 0},
        {"unit": ""},
        {"used": True},
        {"used": "15"},
        {"sessions": -2},
        {"limit": float("inf")},
        {"window": {"start": NOW, "end": NOW}},
        {"window": {"start": "2025-01-01", "end": WINDOW["end"]}},
        {"unexpected": "field"},
    ):
        with pytest.raises(ValidationError):
            Usage.model_validate(data(**extra))
    for keys in ("key,key", "path/to/key", "a,b,c,d,e", "token?secret"):
        with pytest.raises(ValidationError):
            AIUsageConfig(push_keys=keys)


def test_least_squares_handles_irregular_points_no_noise_and_short_histories() -> None:
    assert hourly_rate([(0, 10), (1800, 13), (7200, 16)]) == pytest.approx(36 / 13)
    assert hourly_rate([(0, 8), (200, 8), (500, 8)]) == 0
    assert hourly_rate([(0, 0), (600, 1)]) is None
    assert hourly_rate([(0, 0), (1, 1), (2, 3)]) is None


class Feed:
    def __init__(self) -> None:
        self.app = AIUsageApp(AIUsageConfig(push_keys="lab"))
        self.tester = AppTester(self.app, NOW)
        self.events: list[str] = []

    async def start(self) -> None:
        feed = PushFeed(WebhookStore(lambda: NOW), PushSource(id="lab", name="Lab"))
        ctx = replace(
            self.tester.context(),
            _resolve_source=lambda _: feed,
            _emit_event=lambda event: self.events.append(event.kind),
        )
        await self.app.start(ctx)

    async def tick(
        self, now: datetime, payload: dict[str, Any] | None = None, *, sim: bool = False
    ) -> dict[str, Any]:
        self.tester.now = now
        if payload is not None:
            push = normalise(PushIn(data=payload, ttl=1800), now)
            self.tester.subscriptions["push"].set(snapshot(push, now, simulated=sim))
        await self.app.update(UpdateContext(now, lambda: None))
        return dict(self.app.state()["providers"][0])


async def test_forecast_deduplication_restart_reset_and_expiry() -> None:
    f = Feed()
    await f.start()
    assert (await f.tick(NOW))["used"] is None
    assert (await f.tick(NOW, data()))["rate_per_hour"] is None
    await f.tick(NOW + timedelta(minutes=2))
    assert (await f.tick(NOW + timedelta(minutes=5), data(12)))["rate_per_hour"] is None
    await f.app.stop()
    assert f.tester.subscriptions["push"].closed
    await f.start()
    at = NOW + timedelta(minutes=10)
    view = await f.tick(at, data(16, sessions=4))
    assert view["percent"] == 80
    assert view["rate_per_hour"] == pytest.approx(48)
    assert view["sessions"] == 4
    assert view["exhaustion_at"] == (at + timedelta(minutes=5)).isoformat()
    assert view["month_end_usd"] == pytest.approx(16 + 48 * (13 * 24 + 11 + 50 / 60))
    await f.tick(at + timedelta(minutes=2), data(18))
    assert f.events == ["ai.quota_warning"]
    assert (await f.tick(at + timedelta(minutes=35)))["used"] is None
    window = {"start": WINDOW["end"], "end": "2027-02-01T00:00:00Z"}
    reset = await f.tick(datetime.fromisoformat(WINDOW["end"]), data(2, window=window))
    assert reset["rate_per_hour"] is None
    assert f.events == ["ai.quota_warning", "ai.quota_reset"]


async def test_simulation_never_persists_or_notifies_and_errors_hide_numbers() -> None:
    f = Feed()
    await f.start()
    assert (await f.tick(NOW, data(19), sim=True))["simulated"]
    assert not f.events
    assert not f.tester.storage.keys()
    assert (await f.tick(NOW, data(-2)))["used"] is None
    assert (await f.tick(NOW, data(window={"start": "2025-01-01T00:00Z", "end": WINDOW["start"]})))[
        "used"
    ] is None
    assert (await f.tick(NOW, data(limit=None)))["percent"] is None
    assert not f.events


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
async def test_golden(width: int, height: int, profile: RenderProfile, tmp_path: Path) -> None:
    tester = AppTester(AIUsageApp(AIUsageConfig(simulate=True)), NOW)
    await tester.start()
    image = tester.render(width, height, profile=profile).image
    if profile is RenderProfile.EINK:
        assert {color for _, color in image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
    assert_golden(image, f"ai_usage_{width}x{height}_{profile.value}", tmp_path)


async def test_optional_ui_budget_only_applies_to_uncapped_monthly_usd() -> None:
    feed = Feed()
    feed.app.config = AIUsageConfig(push_keys="lab", monthly_budget_usd=40)
    await feed.start()
    assert (await feed.tick(NOW, data(limit=None)))["percent"] == 20
    assert (await feed.tick(NOW + timedelta(seconds=10), data()))["limit"] == 20
    assert (await feed.tick(NOW + timedelta(seconds=20), data(limit=None, unit="tokens")))[
        "limit"
    ] is None
    assert (await feed.tick(NOW + timedelta(seconds=30), data(limit=None, window=None)))[
        "limit"
    ] is None


async def test_history_bound_decline_and_lookback() -> None:
    feed = Feed()
    await feed.start()
    for n in range(110):
        latest = await feed.tick(NOW + timedelta(minutes=n), data(n))
    assert len(latest["history"]) == 96
    assert latest["rate_per_hour"] == pytest.approx(60)
    assert (await feed.tick(NOW + timedelta(hours=3), data(2)))["rate_per_hour"] is None
    view = await feed.tick(NOW + timedelta(days=2), data(3))
    assert len(view["history"]) == 1


def test_registered_app_reads_two_scoped_push_keys(make_boot: Callable[..., BootConfig]) -> None:
    clock = FakeClock(NOW)
    with running(make_boot(), clock=clock) as client:
        sources = [{"kind": "push", "id": key, "name": key} for key in ("first", "second")]
        saved = client.put("/api/integrations/sources", json={"sources": sources})
        assert saved.status_code == 200
        tokens = saved.json()["new_tokens"]
        config = {"push_keys": "first,second"}
        assert client.put("/api/apps/ai_usage/config", json={"config": config}).status_code == 200
        for index, key in enumerate(("first", "second")):
            payload = {"data": data(index + 1, provider=f"Lab {index}"), "ttl": 60}
            response = client.post(
                f"/api/push/{key}", json=payload, headers={"X-PixelHub-Token": tokens[key]}
            )
            assert response.status_code == 202
        assert client.post("/api/display/active", json={"app": "ai_usage"}).status_code == 200
        with client.websocket_connect("/ws/display") as live:
            assert live.receive_json()["app"] == "ai_usage"
            live.receive_bytes()
            assert client.portal is not None
            client.portal.call(clock.advance, 6)
            actual = client.get("/api/apps/ai_usage/state")
            assert [p["used"] for p in actual.json()["state"]["providers"]] == [1, 2]
            assert all(value not in actual.text for value in tokens.values())
