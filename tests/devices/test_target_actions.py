"""App controls bind to the selected display's saved runtime, including dormant apps."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.apps import BUILTIN_APPS
from pixelhub.sdk import ActionError, NoConfig
from tests.apiclient import hub_of, running
from tests.test_app_actions import Counter, make_engine

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig
    from pixelhub.sdk import AppContext


@pytest.fixture
def client(make_boot: Callable[..., BootConfig]) -> Iterator[TestClient]:
    with running(make_boot(), builtins=(*BUILTIN_APPS, Counter)) as test_client:
        yield test_client


def _display(client: TestClient, name: str) -> str:
    response = client.post("/api/targets/virtual", json={"profile": "lcd-800x480", "name": name})
    assert response.status_code == 201
    return str(response.json()["id"])


def _scope(client: TestClient, path: str) -> dict[str, Any]:
    response = client.get(f"{path}/actions")
    assert response.status_code == 200, response.text
    controls = response.json()
    return {"inherited": controls["inherited"], "revision": controls["revision"]}


def _offered(controls: dict[str, Any]) -> set[str]:
    return {a["id"] for a in controls["actions"] if a["available"]}


def test_private_actions_change_only_the_chosen_timer(client: TestClient) -> None:
    first, second = _display(client, "Desk"), _display(client, "Office")
    paths = [f"/api/targets/{target}/apps/timers" for target in (first, second)]
    for path in paths:
        assert client.put(f"{path}/config", json={"config": {"timer_minutes": 3}}).is_success
    scope = _scope(client, paths[0])
    assert scope["inherited"] is False
    assert client.post(f"{paths[1]}/actions/start", json=scope).status_code == 409
    response = client.post(f"{paths[0]}/actions/start", json=scope)
    assert response.status_code == 200, response.text
    assert _offered(response.json()) == {"pause", "reset"}
    assert _offered(client.get(f"{paths[0]}/actions").json()) == {"pause", "reset"}
    assert _offered(client.get(f"{paths[1]}/actions").json()) == {"start"}
    assert _offered(client.get("/api/apps/timers").json()) == {"start"}
    assert client.post(f"{paths[0]}/actions/start", json=scope).status_code == 409
    assert client.post(f"{paths[0]}/actions/pause", json=scope).status_code == 200


def test_stale_actions_cannot_change_scope_or_apply_to_new_config(client: TestClient) -> None:
    target = _display(client, "Study")
    path = f"/api/targets/{target}/apps/timers"
    start = f"{path}/actions/start"
    shared = _scope(client, path)
    assert shared["inherited"] is True
    assert client.post(start, json={}).status_code == 422
    assert client.post(start, json={**shared, "inherited": False}).status_code == 409
    assert client.put(f"{path}/config", json={"config": {"label": "ONE"}}).is_success
    private = _scope(client, path)
    assert client.post(start, json=shared).status_code == 409
    assert client.put(f"{path}/config", json={"config": {"label": "TWO"}}).is_success
    assert client.post(start, json=private).status_code == 409
    private = _scope(client, path)
    assert client.request("DELETE", f"{path}/config", json={}).is_success
    assert client.post(start, json=private).status_code == 409
    assert client.put("/api/apps/timers/config", json={"config": {"label": "NEW"}}).is_success
    assert client.post(start, json=shared).status_code == 409
    assert _offered(client.get("/api/apps/timers").json()) == {"start"}
    response = client.post(start, json=_scope(client, path))
    assert response.status_code == 200, response.text
    assert _offered(client.get("/api/apps/timers").json()) == {"pause", "reset"}
    assert client.request("DELETE", f"/api/targets/{target}", json={}).is_success
    assert client.post(start, json=private).status_code == 404


def test_unbound_private_actions_start_and_release_a_dormant_app(client: TestClient) -> None:
    target = _display(client, "Desk")
    path = f"/api/targets/{target}/apps/counter"
    assert client.put(f"{path}/config", json={"config": {}}).is_success
    runtime = hub_of(client).devices.runtime(target).instances["counter"]
    assert isinstance(runtime.app.plugin, Counter)
    scope = _scope(client, path)
    assert not runtime.running
    assert runtime.app.plugin.sources == []
    assert client.post(f"{path}/actions/add", json=scope).is_success
    assert runtime.storage.get("count") == 1
    assert "clear" in _offered(client.get(f"{path}/actions").json())
    assert client.post(f"{path}/actions/clear", json=scope).is_success
    assert runtime.storage.get("count") == 0
    assert not runtime.running
    assert runtime.app.plugin.sources == ["api", "api"]
    assert hub_of(client).engine.storage("counter").get("count") is None
    assert client.post(f"{path}/actions/refuse", json=scope).status_code == 409


def test_validation_and_rate_limit_cover_target_and_shared_routes(client: TestClient) -> None:
    target = _display(client, "Test")
    path = f"/api/targets/{target}/apps/timers"
    assert client.put(f"{path}/config", json={"config": {}}).is_success
    scope = _scope(client, path)
    assert client.get(f"/api/targets/{target}/apps/missing/actions").status_code == 404
    assert client.post(f"{path}/actions/missing", json=scope).status_code == 404
    assert client.post(f"{path}/actions/Bad!", json=scope).status_code == 422
    assert client.post(f"{path}/actions/start").status_code == 415
    assert client.put("/api/apps/timers/enabled", json={"enabled": False}).is_success
    assert not _offered(client.get(f"{path}/actions").json())
    assert client.post(f"{path}/actions/start", json=scope).status_code == 409
    assert client.put("/api/apps/timers/enabled", json={"enabled": True}).is_success
    for _ in range(15):
        client.post("/api/apps/timers/actions/reset", json={})
    limited = client.post(f"{path}/actions/start", json=scope)
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1
    client.cookies.clear()
    assert client.get(f"{path}/actions").status_code == 401
    assert client.post(f"{path}/actions/start", json=scope).status_code == 401


def test_removing_display_drains_accepted_action_and_discards_its_data(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _display(client, "Temporary")
    path = f"/api/targets/{target}/apps/counter"
    assert client.put(f"{path}/config", json={"config": {}}).is_success
    hub = hub_of(client)
    runtime = hub.devices.runtime(target).instances["counter"]
    plugin = runtime.app.plugin
    original = plugin.on_action

    async def exercise() -> None:
        accepted = asyncio.Event()
        finish = asyncio.Event()
        draining = asyncio.Event()
        drain = hub.engine.finish_target_inputs

        async def notify_drain(target_id: str) -> None:
            draining.set()
            await drain(target_id)

        async def slow_action(action: str, ctx: AppContext) -> None:
            accepted.set()
            await finish.wait()
            await original(action, ctx)

        monkeypatch.setattr(plugin, "on_action", slow_action)
        monkeypatch.setattr(hub.engine, "finish_target_inputs", notify_drain)
        action = asyncio.create_task(
            hub.run_action(
                "counter", "add", target_id=target, inherited=False, revision=runtime.revision
            )
        )
        await asyncio.wait_for(accepted.wait(), timeout=2)
        remove = asyncio.create_task(hub.devices.delete(target))
        try:
            await asyncio.wait_for(draining.wait(), timeout=2)
            assert hub.targets.get(target) is None
            assert not remove.done()
        finally:
            finish.set()
        await action
        assert await remove
        assert not runtime.running
        assert hub.store.app_data(f"{target}.counter") == {}

    assert client.portal is not None
    client.portal.call(exercise)


async def test_refused_target_action_reaches_caller_without_breaking_shutdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = Counter(NoConfig())
    engine = make_engine(plugin)
    accepted = asyncio.Event()
    finish = asyncio.Event()
    original = plugin.on_action

    async def slow_refusal(action: str, ctx: AppContext) -> None:
        accepted.set()
        await finish.wait()
        await original(action, ctx)

    monkeypatch.setattr(plugin, "on_action", slow_refusal)
    action = asyncio.create_task(engine.run_action("counter", "refuse", target_id="main"))
    await asyncio.wait_for(accepted.wait(), timeout=2)
    shutdown = asyncio.create_task(engine.shutdown())
    await asyncio.sleep(0)
    finish.set()
    with pytest.raises(ActionError, match="not today"):
        await action
    await shutdown
