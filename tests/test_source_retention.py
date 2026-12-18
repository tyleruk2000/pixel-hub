"""Restart-safe source values without replaying events or mixing display histories."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import pytest

from pixelhub.sdk import UpdateContext
from pixelhub.sdk.testing import snapshot
from tests.apiclient import hub_of, running
from tests.integrations.tiles_helpers import SourceTester
from tests.test_tiles_app import ENERGY, NOW, app, tile

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.config import BootConfig


@pytest.mark.parametrize("remember", [True, False])
def test_webhook_restart_preserves_original_time_only_when_enabled(
    make_boot: Callable[..., BootConfig], *, remember: bool
) -> None:
    boot = make_boot()
    hook = {"kind": "webhook", "id": "door", "name": "Door", "raise_event": True}
    if remember:
        hook["remember_last"] = True
    url = "/api/integrations/sources"
    with running(boot) as client:
        saved = client.put(url, json={"sources": [hook]})
        assert saved.is_success, saved.text
        token = saved.json()["new_tokens"]["door"]
        response = client.post(
            "/api/hooks/door",
            json={"value": "private-reading"},
            headers={"x-pixelhub-token": token},
        )
        assert response.status_code == 202
        original = hub_of(client).integrations.webhooks.latest("door")
        assert original is not None
        assert "private-reading" not in client.get("/api/settings/backup").text
    with running(boot) as client:
        restored = hub_of(client).integrations.webhooks.latest("door")
        assert restored == (original if remember else None)
        assert "hook.door" not in client.get("/api/events").text
        assert client.put(url, json={"sources": [dict(hook, remember_last=False)]}).is_success
    with running(boot) as client:
        assert hub_of(client).integrations.webhooks.latest("door") is None


@pytest.mark.parametrize("operation", ["delete", "rotate", "oversize", "replace"])
def test_previous_webhook_value_cannot_reappear(
    make_boot: Callable[..., BootConfig], operation: str
) -> None:
    boot = make_boot()
    hook = {"kind": "webhook", "id": "door", "name": "Door", "remember_last": True}
    url = "/api/integrations/sources"
    with running(boot) as client:
        saved = client.put(url, json={"sources": [hook]})
        assert saved.is_success, saved.text
        token = saved.json()["new_tokens"]["door"]
        auth = {"x-pixelhub-token": token}
        assert client.post("/api/hooks/door", json={"n": 2}, headers=auth).status_code == 202
        if operation == "delete":
            assert client.put(url, json={"sources": []}).is_success
            assert client.put(url, json={"sources": [hook]}).is_success
        elif operation == "rotate":
            assert client.post(f"{url}/door/token", json={}).is_success
        elif operation == "replace":
            push = {"id": "door", "name": "Push", "kind": "push"}
            assert client.put(url, json={"sources": [push]}).is_success
            assert hub_of(client).integrations.webhooks.latest("door") is None
        else:
            response = client.post("/api/hooks/door", json={"text": "x" * 20000}, headers=auth)
            assert response.status_code == 202
    with running(boot) as client:
        assert hub_of(client).integrations.webhooks.latest("door") is None


async def test_sparkline_resumes_within_window_and_expires() -> None:
    first = SourceTester(app(ENERGY), NOW, data={"mqtt:pv": {"value": 41}})
    await first.start()
    await first.stop()
    second = SourceTester(
        app(ENERGY),
        NOW + timedelta(minutes=2),
        data={"mqtt:pv": {"value": 52}},
        storage=first.storage,
    )
    await second.start()
    assert second.app.state()["pages"][0]["tiles"][0]["history"] == [41, 52]
    await second.stop()
    later = SourceTester(app(ENERGY), NOW + timedelta(minutes=61), data={}, storage=first.storage)
    await later.start()
    assert later.app.state()["pages"][0]["tiles"][0]["history"] == [52]
    await later.app.update(UpdateContext(NOW + timedelta(hours=2), lambda: None))
    assert later.app.state()["pages"][0]["tiles"][0]["history"] == []
    await later.stop()


async def test_sparkline_separates_simulation_and_changed_source() -> None:
    first = SourceTester(app(ENERGY), NOW, data={"mqtt:pv": {"value": 17}})
    await first.start()
    assert first.storage.keys()
    await first.stop()
    sim = SourceTester(
        app(ENERGY),
        NOW,
        data={"mqtt:pv": snapshot(123, NOW, simulated=True)},
        storage=first.storage,
    )
    await sim.start()
    assert sim.app.state()["pages"][0]["tiles"][0]["history"] == [123]
    await sim.stop()
    changed = {"tiles": [tile("Other", "new", expression="value", kind="sparkline")]}
    final = SourceTester(app(changed), NOW, data={"mqtt:new": {"value": 63}}, storage=first.storage)
    await final.start()
    assert final.app.state()["pages"][0]["tiles"][0]["history"] == [63]
    await final.stop()
