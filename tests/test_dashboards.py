"""Browser dashboards: model, storage, access (display links, public), the state stream,
redaction, actions and backup."""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Any, ClassVar

import pytest
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from pixelhub.apps import BUILTIN_APPS
from pixelhub.dashboards.feeds import redact
from pixelhub.dashboards.model import DashboardBody, Page, Rect, Widget
from pixelhub.dashboards.templates import TEMPLATES
from pixelhub.sdk import AppManifest, AppPlugin, NoConfig
from tests.apiclient import hub_of, running, wait_for

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fastapi.testclient import TestClient
    from starlette.testclient import WebSocketTestSession

    from pixelhub.config import BootConfig
    from pixelhub.render.canvas import Canvas
    from pixelhub.sdk import RenderContext


class DiaryApp(AppPlugin[NoConfig]):
    """State with a personal key and a secret-looking key."""

    manifest = AppManifest(
        id="diary", name="Diary", description="Test", version="1.0.0", refresh_interval=60
    )
    sensitive_state: ClassVar[tuple[str, ...]] = ("entries",)
    value: ClassVar[int] = 1

    def state(self) -> dict[str, Any]:
        return {
            "count": DiaryApp.value,
            "entries": ["dentist"],
            "nested": {"api_key": "k", "ok": True},
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        del canvas, ctx


def widget(wid: str, kind: str, app: str | None, rect: tuple[int, int, int, int]) -> Widget:
    x, y, w, h = rect
    return Widget(id=wid, type=kind, app=app, landscape=Rect(x=x, y=y, w=w, h=h))


def body(*widgets: Widget, **extra: Any) -> dict[str, Any]:
    page = Page(id="p1", name="One", rows=6, widgets=widgets)
    return DashboardBody(name="Test", pages=(page,), **extra).model_dump(mode="json")


@pytest.fixture
def client(make_boot: Callable[..., BootConfig]) -> Iterator[TestClient]:
    DiaryApp.value = 1
    with running(make_boot(), builtins=(*BUILTIN_APPS, DiaryApp)) as test_client:
        feeds = hub_of(test_client).dashboards.feeds
        feeds.min_interval_s, feeds.poll_s = 0.01, 0.05
        yield test_client


def log_out(client: TestClient) -> None:
    assert client.request("DELETE", "/api/session", json={}).status_code == 204
    client.cookies.clear()


def log_in(client: TestClient) -> None:
    assert client.post("/api/session", json={}).status_code == 200


def create(client: TestClient, **extra: Any) -> str:
    response = client.post(
        "/api/dashboards",
        json={"dashboard": body(widget("w1", "value", "diary", (0, 0, 4, 2)), **extra)},
    )
    assert response.status_code == 201, response.text
    dashboard_id: str = response.json()["dashboard"]["id"]
    return dashboard_id


def receive_until(ws: WebSocketTestSession, kind: str, source: str | None = None) -> dict[str, Any]:
    for _ in range(50):
        message: dict[str, Any] = ws.receive_json()
        if message["type"] == kind and (source is None or message.get("source") == source):
            return message
    raise AssertionError(f"no {kind} message")


# -- model --


def test_overlapping_widgets_are_rejected() -> None:
    with pytest.raises(ValidationError, match="overlap"):
        Page(
            id="p1",
            name="x",
            widgets=(
                widget("w1", "note", None, (0, 0, 4, 2)),
                widget("w2", "note", None, (3, 1, 4, 2)),
            ),
        )


def test_widget_must_fit_the_grid() -> None:
    with pytest.raises(ValidationError, match="past column"):
        widget("w1", "note", None, (10, 0, 4, 2))
    with pytest.raises(ValidationError, match="past row"):
        Page(id="p1", name="x", rows=4, widgets=(widget("w1", "note", None, (0, 3, 2, 2)),))


def test_options_are_bounded() -> None:
    with pytest.raises(ValidationError, match="bytes"):
        Widget(
            id="w1",
            type="note",
            options={"text": "x" * 7000},
            landscape=Rect(x=0, y=0, w=1, h=1),
        )


def stack(*children: dict[str, Any], **options: Any) -> dict[str, Any]:
    return {
        "id": "w1",
        "type": "stack",
        "landscape": {"x": 0, "y": 0, "w": 5, "h": 4},
        "options": options,
        "children": children,
    }


def test_smart_stack_validates_flat_children_and_boundaries() -> None:
    child = {"id": "w2", "type": "gauge", "app": "diary", "options": {"path": "count"}}
    valid = Widget.model_validate(stack(child, {**child, "id": "w3"}, interval_s=12))
    assert valid.sources() == {"diary"}
    assert valid.children[0].options == {"path": "count"}
    assert Widget.model_validate_json(valid.model_dump_json()) == valid
    assert widget("w1", "note", None, (0, 0, 1, 1)).children == ()

    invalid = [
        (stack(child, child), "unique"),
        (stack(*({**child, "id": f"w{i}"} for i in range(9))), "8"),
        (stack({**child, "type": "stack"}), "nested"),
        (stack({**child, "children": ()}), "extra"),
        (stack({**child, "options": {"path": "x" * 7000}}), "bytes"),
        (stack(child, interval_s=0), "interval"),
        (stack(child, interval_s=True), "interval"),
        (stack(child, interval_s=301), "interval"),
        ({**stack(child), "type": "note"}, "children"),
        ({**stack(child), "app": "diary"}, "app"),
    ]
    for data, message in invalid:
        with pytest.raises(ValidationError, match=message):
            Widget.model_validate(data)


def test_stack_round_trips_drafts_publish_duplicate_and_backup(client: TestClient) -> None:
    dashboard_id = create(client)
    url = f"/api/dashboards/{dashboard_id}"
    child = {
        "id": "w2",
        "type": "value",
        "app": "diary",
        "title": "Diary count",
        "options": {"path": "count", "unit": "entries"},
        "appearance": {"accent": "cyan"},
    }
    changed = body(widget("w1", "note", None, (0, 0, 5, 4)))
    changed["pages"][0]["widgets"] = [stack(child, interval_s=9)]
    bad = body(widget("w1", "note", None, (0, 0, 5, 4)))
    bad["pages"][0]["widgets"] = [stack({**child, "app": "not-installed"})]
    invalid = client.put(f"{url}/draft", json=bad)
    assert invalid.status_code == 422, invalid.text
    assert invalid.json()["detail"][0]["loc"] == [
        "body",
        "pages",
        0,
        "widgets",
        0,
        "children",
        0,
        "app",
    ]

    draft = client.put(f"{url}/draft", json=changed)
    assert draft.status_code == 200, draft.text
    assert draft.json()["dashboard"]["pages"][0]["widgets"][0]["children"] == []
    saved_stack = draft.json()["draft"]["pages"][0]["widgets"][0]
    assert saved_stack["children"][0]["appearance"]["accent"] == "cyan"
    assert saved_stack["children"][0]["options"] == child["options"]
    published = client.put(url, json=changed)
    assert published.status_code == 200, published.text
    assert published.json()["dashboard"]["pages"][0]["widgets"][0] == saved_stack
    assert published.json()["draft"] is None

    copy = client.post(f"{url}/duplicate", json={})
    assert copy.status_code == 201, copy.text
    assert copy.json()["dashboard"]["pages"][0]["widgets"][0] == saved_stack
    backup = client.get("/api/settings/backup").json()
    assert backup["dashboards"][0]["pages"][0]["widgets"][0] == saved_stack
    assert client.post("/api/settings/restore", json=backup).status_code == 200
    assert client.get(url).json()["dashboard"]["pages"][0]["widgets"][0] == saved_stack


def test_public_stack_stream_deduplicates_sources_and_keeps_redaction(client: TestClient) -> None:
    document = body(widget("w1", "note", None, (0, 0, 5, 4)), access="public")
    document["pages"][0]["widgets"] = [
        stack(
            {"id": "w2", "type": "value", "app": "diary", "options": {"path": "count"}},
            {"id": "w3", "type": "value", "app": "diary", "options": {"path": "entries.0"}},
            {"id": "w4", "type": "system.health", "app": "@system"},
        ),
        widget("w5", "note", None, (5, 0, 3, 2)).model_dump(mode="json"),
    ]
    created = client.post("/api/dashboards", json={"dashboard": document})
    assert created.status_code == 201, created.text
    dashboard_id = created.json()["dashboard"]["id"]
    log_out(client)
    with client.websocket_connect(f"/ws/dashboard?id={dashboard_id}") as ws:
        assert receive_until(ws, "hello")["access"]["via"] == "public"
        state = receive_until(ws, "state", "diary")["state"]
        assert state == {"count": 1, "nested": {"ok": True}}
        assert hub_of(client).dashboards.feeds.active() == {"diary": 1}
    wait_for(lambda: hub_of(client).dashboards.feeds.active() == {})


def test_every_template_is_valid_and_uses_builtin_apps() -> None:
    installed = {app.manifest.id for app in BUILTIN_APPS} | {"@system"}
    for template in TEMPLATES:
        built = template.build()
        assert built.sources() <= installed, template.id


def test_redact_drops_secret_keys_at_any_depth() -> None:
    assert redact({"a": 1, "token": "x", "b": [{"password": 1, "c": 2}]}) == {
        "a": 1,
        "b": [{"c": 2}],
    }


# -- management API --


def test_create_from_template_publish_draft_and_delete(client: TestClient) -> None:
    assert len(client.get("/api/dashboards/templates").json()) == len(TEMPLATES)
    created = client.post("/api/dashboards", json={"template": "home", "name": "Kitchen"})
    assert created.status_code == 201
    detail = created.json()
    dashboard_id = detail["dashboard"]["id"]
    assert detail["dashboard"]["name"] == "Kitchen"
    assert detail["default"] is True

    edited = {**detail["dashboard"], "name": "Kitchen wall"}
    for key in ("id", "updated_at", "revision"):
        edited.pop(key)
    draft = client.put(f"/api/dashboards/{dashboard_id}/draft", json=edited)
    assert draft.json()["draft"]["name"] == "Kitchen wall"
    assert draft.json()["dashboard"]["name"] == "Kitchen"

    removed = client.request("DELETE", f"/api/dashboards/{dashboard_id}/draft", json={})
    assert removed.json()["draft"] is None
    assert removed.json()["dashboard"] == detail["dashboard"]
    assert client.put(f"/api/dashboards/{dashboard_id}/draft", json=edited).is_success
    published = client.put(f"/api/dashboards/{dashboard_id}", json=edited).json()
    assert published["dashboard"]["name"] == "Kitchen wall"
    assert published["dashboard"]["revision"] == 2
    assert published["draft"] is None

    duplicated = client.post(f"/api/dashboards/{dashboard_id}/duplicate", json={})
    copy = duplicated.json()["dashboard"]["id"]
    assert [d["id"] for d in client.get("/api/dashboards").json()] == [dashboard_id, copy]
    client.put("/api/dashboards/order", json={"ids": [copy, dashboard_id]})
    assert client.get(f"/api/dashboards/{copy}").json()["default"] is True
    assert client.request("DELETE", f"/api/dashboards/{copy}", json={}).status_code == 204
    assert client.get(f"/api/dashboards/{copy}").status_code == 404


def test_unknown_app_is_a_field_error(client: TestClient) -> None:
    response = client.post(
        "/api/dashboards", json={"dashboard": body(widget("w1", "value", "nope", (0, 0, 1, 1)))}
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "pages", 0, "widgets", 0, "app"]


def test_management_needs_a_session(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot(), logged_in=False) as anonymous:
        assert anonymous.get("/api/dashboards").status_code == 401


def test_dashboards_survive_a_restart(make_boot: Callable[..., BootConfig]) -> None:
    boot = make_boot()
    apps = (*BUILTIN_APPS, DiaryApp)
    with running(boot, builtins=apps) as first:
        dashboard_id = create(first)
        token = first.post(f"/api/dashboards/{dashboard_id}/link", json={}).json()["token"]
    with running(boot, logged_in=False, builtins=apps) as second:
        hub = hub_of(second)
        assert [s.dashboard.id for s in hub.dashboards.all()] == [dashboard_id]
        grant = hub.dashboards.access(dashboard_id, signed_in=False, token=token)
        assert grant is not None
        assert grant.via == "token"
    conn = sqlite3.connect(boot.data_dir / "pixelhub.db")
    stored = conn.execute("SELECT token_hash FROM dashboard_tokens").fetchone()[0]
    conn.close()
    assert token not in stored


# -- access --


def test_private_dashboard_needs_a_session_or_its_link(client: TestClient) -> None:
    dashboard_id = create(client)
    other = create(client)
    token = client.post(f"/api/dashboards/{dashboard_id}/link", json={}).json()["token"]
    log_out(client)
    with (
        pytest.raises(WebSocketDisconnect) as refused,
        client.websocket_connect(f"/ws/dashboard?id={dashboard_id}") as ws,
    ):
        ws.receive_json()
    assert refused.value.code == 1008

    with client.websocket_connect(f"/ws/dashboard?id={dashboard_id}&token={token}") as ws:
        hello = receive_until(ws, "hello")
        assert hello["access"] == {"via": "token", "control": False, "signed_in": False}
        state = receive_until(ws, "state", "diary")
        assert state["state"]["entries"] == ["dentist"]  # a link is private: all of it
        assert "api_key" not in state["state"]["nested"]
    # The link is scoped to its dashboard.
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(f"/ws/dashboard?id={other}&token={token}") as ws,
    ):
        ws.receive_json()


def test_revoking_the_link_closes_open_screens(client: TestClient) -> None:
    dashboard_id = create(client)
    token = client.post(f"/api/dashboards/{dashboard_id}/link", json={}).json()["token"]
    hub = hub_of(client)
    log_out(client)
    with client.websocket_connect(f"/ws/dashboard?id={dashboard_id}&token={token}") as ws:
        assert receive_until(ws, "hello")["access"]["via"] == "token"
        log_in(client)
        revoked = client.request("DELETE", f"/api/dashboards/{dashboard_id}/link", json={})
        assert revoked.status_code == 204
        with pytest.raises(WebSocketDisconnect) as closed:
            receive_until(ws, "never")
        assert closed.value.code == 1008
    assert hub.dashboards.access(dashboard_id, signed_in=False, token=token) is None


def test_regenerating_the_link_replaces_the_old_one(client: TestClient) -> None:
    dashboard_id = create(client)
    first = client.post(f"/api/dashboards/{dashboard_id}/link", json={}).json()["token"]
    second = client.post(f"/api/dashboards/{dashboard_id}/link", json={}).json()["token"]
    service = hub_of(client).dashboards
    assert service.access(dashboard_id, signed_in=False, token=first) is None
    assert service.access(dashboard_id, signed_in=False, token=second) is not None


def test_public_dashboard_closes_the_revoked_token_connection(client: TestClient) -> None:
    dashboard_id = create(client, access="public")
    token = client.post(f"/api/dashboards/{dashboard_id}/link", json={}).json()["token"]
    log_out(client)
    with client.websocket_connect(f"/ws/dashboard?id={dashboard_id}&token={token}") as ws:
        assert receive_until(ws, "hello")["access"]["via"] == "token"
        assert receive_until(ws, "state", "diary")["state"]["entries"] == ["dentist"]
        log_in(client)
        revoked = client.request("DELETE", f"/api/dashboards/{dashboard_id}/link", json={})
        assert revoked.status_code == 204
        with pytest.raises(WebSocketDisconnect) as closed:
            receive_until(ws, "hello")
        assert closed.value.code == 1008
        assert closed.value.reason == "access revoked"

    log_out(client)
    with client.websocket_connect(f"/ws/dashboard?id={dashboard_id}&token={token}") as ws:
        assert receive_until(ws, "hello")["access"]["via"] == "public"
        assert "entries" not in receive_until(ws, "state", "diary")["state"]


def test_public_dashboard_hides_sensitive_keys_and_system(client: TestClient) -> None:
    dashboard_id = create(client, access="public")
    detail = client.get(f"/api/dashboards/{dashboard_id}").json()["dashboard"]
    detail["pages"][0]["widgets"].append(
        {
            "id": "w2",
            "type": "system.health",
            "app": "@system",
            "landscape": {"x": 4, "y": 0, "w": 2, "h": 2},
        }
    )
    for key in ("id", "updated_at", "revision"):
        detail.pop(key)
    assert client.put(f"/api/dashboards/{dashboard_id}", json=detail).status_code == 200
    log_out(client)
    with client.websocket_connect(f"/ws/dashboard?id={dashboard_id}") as ws:
        hello = receive_until(ws, "hello")
        assert hello["access"]["via"] == "public"
        state = receive_until(ws, "state", "diary")
        assert "entries" not in state["state"]
        assert state["state"]["count"] == 1
    assert hub_of(client).dashboards.feeds.active().get("@system") is None


# -- the stream --


def test_stream_sends_changes_only_and_stops_feeds(client: TestClient) -> None:
    dashboard_id = create(client)
    hub = hub_of(client)
    with client.websocket_connect(f"/ws/dashboard?id={dashboard_id}") as ws:
        first = receive_until(ws, "state", "diary")
        assert first["meta"]["health"] == "ok"
        assert hub.engine.is_running("diary")
        DiaryApp.value = 2
        second = receive_until(ws, "state", "diary")
        assert second["state"]["count"] == 2
        assert second["rev"] == first["rev"] + 1
    wait_for(lambda: hub.dashboards.feeds.active() == {})
    wait_for(lambda: not hub.engine.is_running("diary"))


def test_publish_reaches_open_screens(client: TestClient) -> None:
    dashboard_id = create(client)
    with client.websocket_connect(f"/ws/dashboard?id={dashboard_id}") as ws:
        receive_until(ws, "hello")
        detail = client.get(f"/api/dashboards/{dashboard_id}").json()["dashboard"]
        for key in ("id", "updated_at", "revision"):
            detail.pop(key)
        client.put(f"/api/dashboards/{dashboard_id}", json={**detail, "name": "Renamed"})
        assert receive_until(ws, "hello")["dashboard"]["name"] == "Renamed"


def test_preview_stream_follows_requested_sources(client: TestClient) -> None:
    with client.websocket_connect("/ws/dashboard?id=preview") as ws:
        assert receive_until(ws, "hello")["dashboard"] is None
        ws.send_json({"type": "sources", "sources": ["diary", "@system", "nope"]})
        assert receive_until(ws, "state", "diary")["state"]["count"] == 1
        assert receive_until(ws, "state", "@system")["state"]["cpu_count"] >= 1


def test_preview_duplicates_do_not_crowd_out_other_sources(client: TestClient) -> None:
    feeds = hub_of(client).dashboards.feeds
    with client.websocket_connect("/ws/dashboard?id=preview") as ws:
        receive_until(ws, "hello")
        ws.send_json({"type": "sources", "sources": ["diary"] * 5000 + ["clock"]})
        wait_for(lambda: feeds.active() == {"diary": 1, "clock": 1})


def test_preview_needs_a_session(client: TestClient) -> None:
    log_out(client)
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect("/ws/dashboard?id=preview") as ws,
    ):
        ws.receive_json()


# -- actions, backup --


def test_display_actions_need_control(client: TestClient) -> None:
    response = client.post(
        "/api/dashboards",
        json={"dashboard": body(widget("w1", "timer", "timers", (0, 0, 3, 3)))},
    )
    dashboard_id = response.json()["dashboard"]["id"]
    link = f"/api/dashboards/{dashboard_id}/link"
    watch = client.post(link, json={}).json()["token"]
    service = hub_of(client).dashboards
    log_out(client)
    url = f"/api/dashboards/{dashboard_id}/actions/timers/start"
    assert client.post(url, json={}, headers={"x-dashboard-token": watch}).status_code == 403
    assert service.access(dashboard_id, signed_in=False, token=watch) is not None
    log_in(client)
    control = client.post(link, json={"control": True}).json()["token"]
    log_out(client)
    started = client.post(url, json={}, headers={"x-dashboard-token": control})
    assert started.status_code == 200, started.text
    assert started.json()["state"]["status"] == "running"
    other = f"/api/dashboards/{dashboard_id}/actions/diary/start"
    assert client.post(other, json={}, headers={"x-dashboard-token": control}).status_code == 403


def test_backup_round_trip_keeps_dashboards_not_links(client: TestClient) -> None:
    dashboard_id = create(client)
    token = client.post(f"/api/dashboards/{dashboard_id}/link", json={}).json()["token"]
    backup = client.get("/api/settings/backup").json()
    assert [d["id"] for d in backup["dashboards"]] == [dashboard_id]
    assert token not in str(backup)
    client.request("DELETE", f"/api/dashboards/{dashboard_id}", json={})
    restored = client.post("/api/settings/restore", json=backup)
    assert restored.status_code == 200, restored.text
    service = hub_of(client).dashboards
    assert [s.dashboard.id for s in service.all()] == [dashboard_id]
    assert service.access(dashboard_id, signed_in=False, token=token) is None
