"""A named browser is a stable address, never an access grant."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from starlette.websockets import WebSocketDisconnect

from tests.apiclient import hub_of, running
from tests.test_dashboards import body, log_out, receive_until

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig

ROOT = "/api/dashboards"
SCREENS = f"{ROOT}/screens"


def board(client: TestClient, name: str) -> str:
    data = body()
    data["name"] = name
    data["pages"].append({**data["pages"][0], "name": "Two", "id": "p2"})
    result = client.post(ROOT, json={"dashboard": data})
    assert result.status_code == 201, result.text
    return str(result.json()["dashboard"]["id"])


def add(client: TestClient, dashboard_id: str, name: str = "Kitchen") -> dict[str, Any]:
    response = client.post(
        SCREENS, json={"name": name, "group": "Home", "dashboard_id": dashboard_id, "page_id": "p2"}
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def test_screen_identity_and_page_survive_restart(make_boot: Callable[..., BootConfig]) -> None:
    boot = make_boot()
    with running(boot) as client:
        dashboard = board(client, "Daily")
        screen = add(client, dashboard)
        assert screen["kind"] == "browser"
        assert screen["page_name"] == "Two"
        assert screen["dashboard_name"] == "Daily"
        assert "status" not in screen
        assert client.get(SCREENS).json() == [screen]
        assert client.request("DELETE", f"{ROOT}/{dashboard}", json={}).status_code == 422
        for patch in ({"page_id": "p3"}, {"name": " "}, {"token": "unsafe"}):
            data = {"name": "Hall", "dashboard_id": dashboard, **patch}
            assert client.post(SCREENS, json=data).status_code == 422
    with running(boot, logged_in=False) as second:
        assert second.get(SCREENS).status_code == 401
        assert hub_of(second).dashboards.resolve(screen["id"]) == dashboard


def test_switch_live_and_reject_stale_edits(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        first, second = board(client, "Daily"), board(client, "Night")
        screen, other = add(client, first), add(client, first, "Desk")
        path = f"{SCREENS}/{screen['id']}"
        with client.websocket_connect(f"/ws/dashboard?id={screen['id']}") as socket:
            hello = receive_until(socket, "hello")
            assert hello["dashboard"]["id"] == first
            assert hello["start_page"] == "p2"
            data = {"dashboard_id": second, "name": "Bedroom", "revision": screen["revision"]}
            saved = client.put(path, json=data)
            assert saved.status_code == 200, saved.text
            hello = receive_until(socket, "hello")
            assert hello["dashboard"]["id"] == second
            assert hello["start_page"] is None
            assert client.put(path, json=data).status_code == 409
            assert client.request("DELETE", path, json={"revision": 1}).status_code == 409
            assert client.request("DELETE", path, json={"revision": 2}).status_code == 204
            with pytest.raises(WebSocketDisconnect) as closed:
                receive_until(socket, "hello")
            assert closed.value.code == 1008
        assert client.get(SCREENS).json() == [other]


def test_named_screen_never_grants_private_access(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        first, second = board(client, "Daily"), board(client, "Night")
        screen = add(client, first)
        url = f"/ws/dashboard?id={screen['id']}"
        token = client.post(f"{ROOT}/{first}/link", json={}).json()["token"]
        wrong = client.post(f"{ROOT}/{second}/link", json={}).json()["token"]
        assert token not in client.get(SCREENS).text
        assert token not in client.get("/api/settings/backup").text
        log_out(client)
        for suffix in ("", f"&token={wrong}"):
            with client.websocket_connect(url + suffix) as ws, pytest.raises(WebSocketDisconnect):
                ws.receive_json()
        with client.websocket_connect(f"{url}&token={token}") as ws:
            assert receive_until(ws, "hello")["access"]["via"] == "token"


def test_backup_and_removed_start_page(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        dashboard = board(client, "Daily")
        screen = add(client, dashboard)
        backup = client.get("/api/settings/backup").json()
        saved = backup["browser_screens"]
        assert [s["id"] for s in saved] == [screen["id"]]
        for broken in ([*saved, *saved], [{**saved[0], "dashboard_id": "db_missing"}]):
            data = {**backup, "browser_screens": broken}
            assert client.post("/api/settings/restore", json=data).status_code == 422
        assert client.get(SCREENS).json() == [screen]
        assert client.put(f"{ROOT}/{dashboard}", json=body()).status_code == 200
        updated = client.get(SCREENS).json()[0]
        assert updated["page_id"] is None
        assert updated["page_name"] == "One"
        assert updated["revision"] > screen["revision"]
        assert client.post("/api/settings/restore", json=backup).status_code == 200
        restored = client.get(SCREENS).json()[0]
        assert restored["revision"] > updated["revision"]
        assert restored == {**screen, "revision": restored["revision"]}


def test_alias_rechecks_grants_and_published_pages(make_boot: Callable[..., BootConfig]) -> None:
    """A wall link never follows a reassignment into a different private dashboard."""
    with running(make_boot()) as client:
        first, second = board(client, "Daily"), board(client, "Night")
        screen = add(client, first)
        token = client.post(f"{ROOT}/{first}/link", json={}).json()["token"]
        saved = dict(client.cookies)
        client.cookies.clear()
        with client.websocket_connect(f"/ws/dashboard?id={screen['id']}&token={token}") as ws:
            assert receive_until(ws, "hello")["start_page"] == "p2"
            client.cookies.update(saved)
            data = {"name": "Den", "revision": 1, "dashboard_id": first, "page_id": "p1"}
            path = f"{SCREENS}/{screen['id']}"
            assert client.put(path, json=data).status_code == 200
            assert receive_until(ws, "hello")["start_page"] == "p1"
            data.update(revision=2, dashboard_id=second)
            assert client.put(path, json=data).status_code == 200
            with pytest.raises(WebSocketDisconnect) as closed:
                receive_until(ws, "hello")
            assert closed.value.reason == "access revoked"


def test_restore_with_equal_revision_updates_viewer_and_rejects_old_editor(
    make_boot: Callable[..., BootConfig],
) -> None:
    with running(make_boot()) as client:
        dashboard = board(client, "Daily")
        screen = add(client, dashboard)
        backup = client.get("/api/settings/backup").json()
        backup["browser_screens"][0]["name"] = "Restored screen"
        backup["dashboards"][0]["name"] = "Restored layout"
        with client.websocket_connect(f"/ws/dashboard?id={screen['id']}") as ws:
            before = receive_until(ws, "hello")["dashboard"]
            assert before["name"] == "Daily"
            assert client.post("/api/settings/restore", json=backup).status_code == 200
            saved = client.get(SCREENS).json()[0]
            assert saved["revision"] > screen["revision"]
            stale = {
                "name": "Old editor",
                "dashboard_id": dashboard,
                "revision": screen["revision"],
            }
            assert client.put(f"{SCREENS}/{screen['id']}", json=stale).status_code == 409
            assert (
                client.get(f"{ROOT}/{dashboard}").json()["dashboard"]["revision"]
                > before["revision"]
            )
            assert receive_until(ws, "hello")["dashboard"]["name"] == "Restored layout"
