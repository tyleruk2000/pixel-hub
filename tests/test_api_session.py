"""Passwordless management sessions, optional onboarding and CSRF defences."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from pixelhub.store import MIGRATIONS
from pixelhub.store.database import connect, prepare_data_dir
from tests.apiclient import complete_setup, hub_of, running
from tests.devicekit import device_http, pair, ws_headers

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.config import BootConfig

MANAGEMENT = [
    ("GET", "/api/apps"),
    ("GET", "/api/apps/clock"),
    ("PUT", "/api/apps/clock/config"),
    ("PUT", "/api/apps/clock/enabled"),
    ("GET", "/api/apps/clock/logs"),
    ("GET", "/api/apps/clock/state"),
    ("GET", "/api/display/settings"),
    ("PUT", "/api/display/settings"),
    ("POST", "/api/display/active"),
    ("GET", "/api/display/clients"),
    ("GET", "/api/automation"),
    ("PUT", "/api/automation"),
    ("POST", "/api/events"),
    ("DELETE", "/api/events/active"),
    ("DELETE", "/api/display/active"),
    ("POST", "/api/diagnostics/test-pattern"),
    ("DELETE", "/api/diagnostics/test-pattern"),
    ("GET", "/api/system"),
    ("GET", "/api/events"),
    ("GET", "/api/settings/general"),
    ("PUT", "/api/settings/general"),
    ("GET", "/api/settings/secrets"),
    ("PUT", "/api/settings/secrets/key"),
    ("DELETE", "/api/settings/secrets/key"),
    ("GET", "/api/settings/backup"),
    ("POST", "/api/settings/restore"),
    ("POST", "/api/setup"),
    ("GET", "/api/dashboards"),
    ("GET", "/api/targets"),
]


def test_first_run_has_no_code_and_setup_can_be_skipped(
    make_boot: Callable[..., BootConfig],
) -> None:
    boot = make_boot()
    with running(boot, logged_in=False) as client:
        assert not (boot.data_dir / "setup-code").exists()
        assert client.get("/api/session").json() == {"setup_required": True, "authenticated": False}
        assert not client.cookies
        assert not hub_of(client).store.sessions()
        response = client.post("/api/session", json={})
        assert response.json() == {"setup_required": True, "authenticated": True}
        cookie = response.headers["set-cookie"]
        assert "HttpOnly" in cookie
        assert "SameSite=strict" in cookie
        assert "Secure" not in cookie
        assert client.get("/api/apps").is_success
        assert client.get("/api/automation").json()["status"]["active"] == "clock"
        assert client.get("/api/display").json()["active_app"] == "clock"
        assert client.get("/api/settings/general").is_success
        assert client.post("/api/setup", json={}).json() == {
            "setup_required": False,
            "authenticated": True,
        }
        assert client.post("/api/setup", json={}).is_success
    with running(boot, logged_in=False) as client:
        assert client.post("/api/session", json={}).json() == {
            "setup_required": False,
            "authenticated": True,
        }


def test_upgrade_preserves_settings_and_secrets_without_a_login(
    make_boot: Callable[..., BootConfig],
) -> None:
    boot = make_boot()
    path = prepare_data_dir(boot.data_dir)
    code_file = boot.data_dir / "setup-code"
    code_file.write_text("obsolete", encoding="utf-8")
    # Exercise a real pairing, then copy its persisted rows into the pre-upgrade schema.
    seed = make_boot(data_dir=boot.data_dir.parent / "seed")
    with running(seed) as initial:
        display, display_id = pair(initial, "eink-792x272", "Desk")
    previous = connect(prepare_data_dir(seed.data_dir))
    db = connect(path, MIGRATIONS[:5])
    db.executemany(
        "INSERT INTO targets VALUES (?, ?, ?)", previous.execute("SELECT * FROM targets")
    )
    db.executemany(
        "INSERT INTO device_tokens VALUES (?, ?, ?, ?, ?)",
        previous.execute("SELECT * FROM device_tokens"),
    )
    previous.close()
    db.execute("INSERT INTO admin VALUES (1, 'obsolete', '2026-11-29T10:00:00+00:00')")
    db.execute("INSERT INTO secrets VALUES ('test.key', 'saved', '2026-11-29T10:00:00+00:00')")
    db.execute("INSERT INTO settings VALUES ('general', ?)", ('{"timezone":"Europe/London"}',))
    db.close()
    with running(boot, logged_in=False) as client:
        assert client.post("/api/session", json={}).json() == {
            "setup_required": False,
            "authenticated": True,
        }
        assert not code_file.exists()
        assert client.get("/api/settings/general").json()["timezone"] == "Europe/London"
        assert hub_of(client).store.secret("test.key") == "saved"
        assert client.get(f"/api/targets/{display_id}").json()["name"] == "Desk"
        with device_http(client) as panel:
            config = panel.get("/api/device/v1/config", headers=ws_headers(display))
            assert config.status_code == 200
            assert config.json()["time"]["timezone"] == "Europe/London"
        assert client.get("/api/settings/secrets").json()[0]["name"] == "test.key"
        assert "saved" not in client.get("/api/settings/secrets").text
    db = connect(path)
    assert not db.execute("SELECT * FROM sqlite_master WHERE name='admin'").fetchall()
    db.close()


def test_secure_cookie_over_https(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot(), logged_in=False) as client:
        client.base_url = client.base_url.copy_with(scheme="https")
        response = client.post("/api/session", json={})
        assert "Secure" in response.headers["set-cookie"]


def test_session_reuse_revocation_and_retired_password_endpoints(
    make_boot: Callable[..., BootConfig],
) -> None:
    with running(make_boot(), logged_in=False) as client:
        first = client.post("/api/session", json={})
        token = first.cookies["pixelhub_session"]
        assert "set-cookie" not in client.post("/api/session", json={}).headers
        assert len(hub_of(client).store.sessions()) == 1
        assert client.post("/api/session", json={"password": "legacy"}).status_code == 422
        assert client.post("/api/session/password", json={}).status_code in (404, 405)
        assert client.post("/api/setup", json={"code": "legacy"}).status_code == 422
        assert client.request("DELETE", "/api/session", json={}).status_code == 204
        assert client.get("/api/apps").status_code == 401
        assert client.get("/api/session").json()["authenticated"] is False
        client.cookies.set("pixelhub_session", token, domain="testserver.local")
        assert client.get("/api/apps").status_code == 401
        second = client.post("/api/session", json={})
        assert second.cookies["pixelhub_session"] != token
        assert len(hub_of(client).store.sessions()) == 1


def test_session_creation_requires_a_same_origin_json_write(
    make_boot: Callable[..., BootConfig],
) -> None:
    with running(make_boot(), logged_in=False) as client:
        assert client.post("/api/session", content="{}").status_code == 415
        for headers in (
            {"origin": "https://evil.example"},
            {"origin": "https://testserver"},
            {"origin": "null"},
            {"origin": "http://[malformed"},
            {"sec-fetch-site": "cross-site"},
            {"sec-fetch-site": "same-site"},
        ):
            assert client.post("/api/session", json={}, headers=headers).status_code == 403
        assert hub_of(client).store.sessions() == []
        assert client.post(
            "/api/session", json={}, headers={"origin": "http://testserver"}
        ).is_success


@pytest.mark.parametrize(("method", "path"), MANAGEMENT)
def test_management_requires_a_session(
    make_boot: Callable[..., BootConfig], method: str, path: str
) -> None:
    with running(make_boot(), logged_in=False) as client:
        response = client.request(method, path, json={})
        assert response.status_code == 401
        assert response.json() == {"detail": "management session required"}
        complete_setup(client)
        client.cookies.clear()
        assert client.request(method, path, json={}).status_code == 401
        client.cookies.set("pixelhub_session", "forged-token")
        assert client.request(method, path, json={}).status_code == 401


def test_cross_site_writes_are_refused(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        body = {"app": "testpattern"}
        form = client.post("/api/display/active", data=body)  # what an HTML form can send
        assert form.status_code == 415
        text = client.post(
            "/api/display/active",
            content='{"app":"testpattern"}',
            headers={"content-type": "text/plain"},
        )
        assert text.status_code == 415
        evil = client.post(
            "/api/display/active", json=body, headers={"origin": "http://evil.example"}
        )
        assert evil.status_code == 403
        site = client.post(
            "/api/display/active", json=body, headers={"sec-fetch-site": "cross-site"}
        )
        assert site.status_code == 403
        login = client.post("/api/session", json={}, headers={"origin": "http://evil.example"})
        assert login.status_code == 403
        same = client.post(
            "/api/display/active",
            json=body,
            headers={"origin": "http://testserver", "sec-fetch-site": "same-origin"},
        )
        assert same.status_code == 200
        assert client.get("/api/apps", headers={"origin": "http://evil.example"}).status_code == 200
