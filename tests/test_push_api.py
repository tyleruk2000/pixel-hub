"""Push keys end to end: ``/api/push/<key>``, ``/api/notify`` and ``/api/goto/<app>``, with
their tokens, scopes, limits, validation and time to live."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.integrations.custom.push import PushError, PushIn, normalise, parse_push
from pixelhub.sdk.push import read_push
from tests.apiclient import complete_setup, hub_of, running
from tests.fakes import FakeClock

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
ALERTS = {"id": "alerts", "name": "Alerts", "action": {"kind": "alert"}, "cooldown_s": 0}


@pytest.fixture
def client(make_boot: Callable[..., BootConfig]) -> Iterator[TestClient]:
    with running(make_boot()) as c:
        yield c


def save_key(client: TestClient, **extra: Any) -> str:
    body = {"sources": [{"kind": "push", "id": "build", "name": "CI build", **extra}]}
    saved = client.put("/api/integrations/sources", json=body)
    assert saved.status_code == 200, saved.text
    out = saved.json()
    assert out["states"][0]["webhook_path"] == "/api/push/build"
    assert out["sources"]["sources"][0]["token_hash"] == ""
    token: str = out["new_tokens"]["build"]
    return token


def auth(token: str) -> dict[str, str]:
    return {"x-pixelhub-token": token}


# -- parsing -----------------------------------------------------------------------------


def test_parses_json_forms_text_and_bare_numbers() -> None:
    full = parse_push(
        b'{"value": 42.5, "unit": "kWh", "level": "warn", "progress": 40, "items": ["a"], '
        b'"ttl": 60, "title": "Solar", "icon": "sun"}',
        "application/json",
    )
    assert (full.value, full.unit, full.level, full.progress, full.items) == (
        42.5,
        "kWh",
        "warn",
        40,
        ("a",),
    )
    assert parse_push(b"17", "application/json").value == 17
    form = parse_push(
        b"value=12&items=one,two&items=three&level=ok", "application/x-www-form-urlencoded"
    )
    assert (form.value, form.items, form.level) == (12.0, ("one", "two", "three"), "ok")
    assert parse_push(b"Rinse, 12 min left", "text/plain").text == "Rinse, 12 min left"


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (b"{}", "application/json"),
        (b'{"level": "panic", "value": 1}', "application/json"),
        (b'{"progress": 101}', "application/json"),
        (b'{"value": 1, "extra": 2}', "application/json"),
        (b'{"items": ["x", "x", "x", "x", "x", "x", "x", "x", "x", "x", "x"]}', "application/json"),
        (b'{"ttl": 0, "value": 1}', "application/json"),
        (b"[1, 2]", "application/json"),
        (b"{nope", "application/json"),
        (b"<x/>", "application/xml"),
        (b"\xff", "text/plain"),
        (b'{"value": 1e300}', "application/json"),
    ],
)
def test_rejects_invalid_pushes(body: bytes, content_type: str) -> None:
    with pytest.raises(PushError):
        parse_push(body, content_type)


def test_ttl_expires_the_value() -> None:
    stored = normalise(PushIn(value=3, ttl=60), NOW)
    fresh = read_push(stored, NOW + timedelta(seconds=59))
    expired = read_push(stored, NOW + timedelta(seconds=60))
    assert fresh is not None
    assert not fresh.expired
    assert expired is not None
    assert expired.expired
    forever = read_push(normalise(PushIn(value=3), NOW), NOW + timedelta(days=400))
    assert forever is not None
    assert not forever.expired
    assert read_push({"open": True}, NOW) is None  # a raw webhook document


# -- /api/push ---------------------------------------------------------------------------


def test_push_end_to_end(client: TestClient) -> None:
    token = save_key(client)
    url = "/api/push/build"
    assert client.post(url, json={"value": 1}).status_code == 403
    assert client.post(url, json={"value": 1}, headers=auth("nope")).status_code == 403
    assert client.post("/api/push/other", json={"value": 1}, headers=auth(token)).status_code == 404
    assert client.post(url, json={"level": "panic"}, headers=auth(token)).status_code == 422
    big = client.post(
        url, content=b"x" * 20_000, headers=auth(token) | {"content-type": "text/plain"}
    )
    assert big.status_code == 413
    ok = client.post(url, json={"value": 87, "unit": "%", "ttl": 120}, headers=auth(token))
    assert ok.status_code == 202, ok.text
    assert ok.json()["expires_at"] is not None
    bearer = client.post(
        url, json={"progress": 30, "title": "Deploy"}, headers={"authorization": f"Bearer {token}"}
    )
    assert bearer.status_code == 202
    by_query = client.post(
        f"{url}?token={token}",
        content=b"value=5&level=error",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert by_query.status_code == 202
    door = client.post(
        f"{url}?ttl=600", content=b"open", headers=auth(token) | {"content-type": "text/plain"}
    )
    assert door.status_code == 202
    assert door.json()["expires_at"] is not None
    assert client.post(f"{url}?ttl=0", json={"value": 1}, headers=auth(token)).status_code == 422
    by_query = client.post(
        f"{url}?token={token}",
        content=b"value=5&level=error",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert by_query.status_code == 202
    latest = hub_of(client).integrations.webhooks.latest("build")
    assert latest is not None
    assert isinstance(latest.value, dict)
    assert (latest.value["value"], latest.value["level"], latest.value["expires_at"]) == (
        5.0,
        "error",
        None,
    )
    preview = client.post(
        "/api/integrations/preview",
        json={"source": {"kind": "custom", "source": "build"}, "expression": "level | upper"},
    ).json()
    assert preview["text"] == "ERROR"
    # The raw webhook endpoint does not accept a push key, and vice versa.
    assert client.post("/api/hooks/build", json={}, headers=auth(token)).status_code == 404


def test_push_is_rate_limited(client: TestClient) -> None:
    token = save_key(client)
    codes = [
        client.post("/api/push/build", json={"value": n}, headers=auth(token)).status_code
        for n in range(14)
    ]
    assert codes[:10] == [202] * 10
    assert 429 in codes
    limited = client.post("/api/push/build", json={"value": 1}, headers=auth(token))
    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) >= 1


def test_new_token_replaces_the_old_one(client: TestClient) -> None:
    token = save_key(client)
    fresh = client.post("/api/integrations/sources/build/token", json={}).json()
    assert fresh["webhook_path"] == "/api/push/build"
    assert client.post("/api/push/build", json={"value": 1}, headers=auth(token)).status_code == 403
    assert (
        client.post("/api/push/build", json={"value": 1}, headers=auth(fresh["token"])).status_code
        == 202
    )


# -- /api/notify -------------------------------------------------------------------------


def test_notify_needs_the_scope(client: TestClient) -> None:
    token = save_key(client)
    assert client.post("/api/notify", json={"title": "Hi"}).status_code == 403
    refused = client.post("/api/notify", json={"title": "Hi"}, headers=auth(token))
    assert refused.status_code == 403
    assert "may not raise notifications" in refused.json()["detail"]


def test_notify_raises_an_event_through_the_triggers(client: TestClient) -> None:
    token = save_key(client, allow_notify=True)
    automation = client.get("/api/automation").json()["settings"]
    trigger = ALERTS | {"source": "push"}
    assert (
        client.put("/api/automation", json=automation | {"triggers": [trigger]}).status_code == 200
    )
    for bad in ({"title": ""}, {"title": "x", "priority": 101}, {"title": "x", "kind": "Bad Kind"}):
        assert client.post("/api/notify", json=bad, headers=auth(token)).status_code == 422, bad
    shown = client.post(
        "/api/notify",
        json={"title": "Build failed", "detail": "main #42", "priority": "high"},
        headers=auth(token),
    )
    assert shown.status_code == 200, shown.text
    assert shown.json()["outcome"] == "shown"
    assert client.get("/api/display").json()["active_app"] == "alert"
    content = hub_of(client).alert_content()
    assert content is not None
    assert content.title == "Build failed"
    cleared = client.post(
        "/api/notify", json={"title": "Build failed", "clear": True}, headers=auth(token)
    )
    assert cleared.json()["outcome"] == "cleared"
    assert client.get("/api/display").json()["active_app"] == "clock"
    text = client.post(
        "/api/notify",
        content=b"Door open",
        headers=auth(token) | {"content-type": "text/plain"},
    )
    assert text.json()["outcome"] == "shown"


# -- /api/goto ---------------------------------------------------------------------------


def test_goto_is_off_by_default_and_shows_the_app(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot(), clock=FakeClock()) as client:
        token = save_key(client, allow_notify=True)
        refused = client.post("/api/goto/countdown", headers=auth(token))
        assert refused.status_code == 403
        token = save_key_again(client, allow_control=True)
        shown = client.post("/api/goto/countdown", headers=auth(token))
        assert shown.status_code == 200, shown.text
        assert client.get("/api/display").json()["active_app"] == "countdown"
        assert client.post("/api/goto/nosuchapp", headers=auth(token)).status_code == 404
        assert client.post("/api/goto/countdown").status_code == 403


def save_key_again(client: TestClient, **extra: Any) -> str:
    """Change a key's scopes (its token stays), then return a fresh token for it."""
    body = {"sources": [{"kind": "push", "id": "build", "name": "CI build", **extra}]}
    assert client.put("/api/integrations/sources", json=body).json()["new_tokens"] == {}
    token: str = client.post("/api/integrations/sources/build/token", json={}).json()["token"]
    return token


def test_dashboard_grants_and_return_from_push_takeover(client: TestClient) -> None:
    token = save_key(client, allow_notify=True)
    settings = client.get("/api/automation").json()["settings"]
    trigger = ALERTS | {"source": "push"}
    assert client.put("/api/automation", json=settings | {"triggers": [trigger]}).is_success
    created = client.post("/api/dashboards", json={"template": "home", "name": "Office"})
    url = "/api/dashboards/" + created.json()["dashboard"]["id"]
    control = client.post(f"{url}/link", json={"control": True}).json()["token"]
    other = client.post("/api/dashboards", json={"template": "home", "name": "Hall"})
    other_url = "/api/dashboards/" + other.json()["dashboard"]["id"]
    watch = client.post(f"{other_url}/link", json={}).json()["token"]
    assert client.post("/api/display/active", json={"app": "word_clock"}).is_success
    shown = client.post("/api/notify", json={"title": "Doorbell"}, headers=auth(token))
    assert shown.json()["outcome"] == "shown"
    assert client.get("/api/display").json()["active_app"] == "alert"
    hub = hub_of(client)
    client.cookies.clear()
    denied = client.post(
        f"{other_url}/takeover/dismiss", json={}, headers={"x-dashboard-token": watch}
    )
    assert denied.status_code == 403
    assert hub.alert_content() is not None
    dismissed = client.post(
        f"{url}/takeover/dismiss", json={}, headers={"x-dashboard-token": control}
    )
    assert dismissed.status_code == 204
    assert hub.alert_content() is None
    complete_setup(client)
    assert client.get("/api/display").json()["active_app"] == "word_clock"
