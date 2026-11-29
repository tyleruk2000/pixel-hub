"""First-run setup, login, logout, password change, rate limiting and CSRF defences."""

from __future__ import annotations

import os
import stat
from typing import TYPE_CHECKING

import pytest

from pixelhub.auth.limiter import FREE_ATTEMPTS
from tests.apiclient import PASSWORD, complete_setup, hub_of, running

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
    ("POST", "/api/session/password"),
]


def test_setup_flow(make_boot: Callable[..., BootConfig]) -> None:
    boot = make_boot()
    with running(boot, logged_in=False) as client:
        assert client.get("/api/session").json() == {"setup_required": True, "authenticated": False}
        code = hub_of(client).auth.setup_code
        assert code is not None
        code_file = boot.data_dir / "setup-code"
        assert code_file.read_text(encoding="utf-8").strip() == code
        if os.name != "nt":
            assert stat.S_IMODE(code_file.stat().st_mode) == 0o600
        assert client.post("/api/session", json={"password": "anything"}).status_code == 409

        short = client.post("/api/setup", json={"code": code, "password": "short"})
        assert short.status_code == 422
        wrong = client.post("/api/setup", json={"code": "AAAA-AAAA", "password": PASSWORD})
        assert wrong.status_code == 401
        assert wrong.json() == {"detail": "the setup code is not correct"}

        response = client.post("/api/setup", json={"code": code.lower(), "password": PASSWORD})
        assert response.status_code == 200
        cookie = response.headers["set-cookie"]
        assert "HttpOnly" in cookie
        assert "SameSite=strict" in cookie
        assert "Secure" not in cookie  # plain http in tests
        assert not code_file.exists()
        assert client.get("/api/session").json() == {"setup_required": False, "authenticated": True}
        again = client.post("/api/setup", json={"code": code, "password": PASSWORD})
        assert again.status_code == 409


def test_secure_cookie_over_https(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot(), logged_in=False) as client:
        client.base_url = client.base_url.copy_with(scheme="https")
        code = hub_of(client).auth.setup_code
        response = client.post("/api/setup", json={"code": code, "password": PASSWORD})
        assert "Secure" in response.headers["set-cookie"]


def test_login_logout_and_password_change(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        assert (
            client.delete("/api/session", headers={"content-type": "application/json"}).status_code
            == 204
        )
        assert client.get("/api/session").json()["authenticated"] is False
        assert client.get("/api/apps").status_code == 401
        assert client.post("/api/session", json={"password": "wrong"}).status_code == 401
        assert client.post("/api/session", json={"password": PASSWORD}).status_code == 200
        assert client.get("/api/apps").status_code == 200

        change = {"current": PASSWORD, "new": "a brand new password"}
        bad = client.post("/api/session/password", json={**change, "current": "nope"})
        assert bad.status_code == 403
        assert client.post("/api/session/password", json=change).status_code == 204
        assert client.get("/api/apps").status_code == 200  # this session survives
        client.delete("/api/session", headers={"content-type": "application/json"})
        assert client.post("/api/session", json={"password": PASSWORD}).status_code == 401
        assert client.post("/api/session", json={"password": change["new"]}).status_code == 200


def test_login_rate_limit(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        client.cookies.clear()
        for _ in range(FREE_ATTEMPTS):
            assert client.post("/api/session", json={"password": "guess"}).status_code == 401
        limited = client.post("/api/session", json={"password": PASSWORD})
        assert limited.status_code == 429
        assert limited.headers["retry-after"] == "1"


@pytest.mark.parametrize(("method", "path"), MANAGEMENT)
def test_management_requires_a_session(
    make_boot: Callable[..., BootConfig], method: str, path: str
) -> None:
    with running(make_boot(), logged_in=False) as client:
        response = client.request(method, path, json={})
        assert response.status_code == 401
        assert response.json() == {"detail": "setup required"}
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
        login = client.post(
            "/api/session", json={"password": PASSWORD}, headers={"origin": "http://evil.example"}
        )
        assert login.status_code == 403
        same = client.post(
            "/api/display/active",
            json=body,
            headers={"origin": "http://testserver", "sec-fetch-site": "same-origin"},
        )
        assert same.status_code == 200
        assert client.get("/api/apps", headers={"origin": "http://evil.example"}).status_code == 200
