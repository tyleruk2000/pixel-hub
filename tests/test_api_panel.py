"""The LED panel through the API and the hub, with a fake ``rgbmatrix`` module."""

from __future__ import annotations

import sys
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient

from pixelhub.api import create_app
from pixelhub.displays.hub75 import driver
from pixelhub.displays.hub75.host import Host
from pixelhub.privileges import running_as
from tests import fake_rgbmatrix
from tests.apiclient import PASSWORD, hub_of, running, wait_for

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from pixelhub.config import BootConfig

ENABLED: dict[str, Any] = {"enabled": True}  # defaults: Adafruit bonnet, 2 x 64x64


@pytest.fixture(autouse=True)
def fake(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "rgbmatrix", fake_rgbmatrix.module())
    monkeypatch.setattr(
        driver, "probe_host", lambda: Host(euid=0, sound_module_loaded=False, model="")
    )


@pytest.fixture
def client(make_boot: Callable[..., BootConfig]) -> Iterator[TestClient]:
    with running(make_boot()) as test_client:
        yield test_client


@contextmanager
def restarted(boot: BootConfig) -> Iterator[TestClient]:
    """A second start with the same data, starting the panel driver the way the CLI does."""
    app = create_app(boot)
    hub_of_app = app.state.hub
    hub_of_app.panel.initialise()
    with TestClient(app) as test_client:
        login = test_client.post("/api/session", json={"password": PASSWORD})
        assert login.status_code == 200, login.text
        yield test_client


def matrix() -> fake_rgbmatrix.RGBMatrix:
    assert fake_rgbmatrix.RGBMatrix.instances, "the driver was not started"
    return fake_rgbmatrix.RGBMatrix.instances[-1]


def test_needs_a_session(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot(), logged_in=False) as client:
        assert client.get("/api/display/panel").status_code == 401
        assert client.get("/api/display/panel/status").status_code == 401
        assert client.put("/api/display/panel", json=ENABLED).status_code == 401
        assert client.post("/api/system/restart", json={}).status_code == 401


def test_defaults_and_validation(client: TestClient) -> None:
    settings = client.get("/api/display/panel").json()
    assert settings["enabled"] is False
    assert settings["hardware_mapping"] == "adafruit-hat"
    assert (settings["cols"], settings["rows"], settings["chain_length"]) == (64, 64, 2)
    bad = [
        {"parallel": 2},  # the bonnet has one chain
        {"rows": 63},
        {"cols": 8},
        {"led_rgb_sequence": "RRB"},
        {"hardware_mapping": "rpi5"},
        {"cols": 256, "chain_length": 3},  # wider than 512
        {"colour": {"gamma": 9}},
        {"daemon": 1},
    ]
    for body in bad:
        assert client.put("/api/display/panel", json=body).status_code == 422, body
    assert client.put("/api/display/panel", json={"parallel": 2, "hardware_mapping": "regular"})
    assert client.get("/api/display/panel").json()["parallel"] == 2


def test_enabling_sets_the_display_size_and_needs_a_restart(client: TestClient) -> None:
    display = {"width": 64, "height": 32, "brightness": 50, "rotation": 0}
    assert client.put("/api/display/settings", json=display).status_code == 200
    saved = client.put("/api/display/panel", json=ENABLED)
    assert saved.status_code == 200
    assert client.get("/api/display/settings").json() == display | {"width": 128, "height": 64}
    status = client.get("/api/display/panel/status").json()
    assert status["state"] == "disabled"
    assert status["restart_required"] is True
    assert status["restart_reasons"] == ["enabled"]
    assert "restart PixelHub" in status["message"]
    assert status["running_as"] == running_as()
    clash = client.put("/api/display/settings", json=display)
    assert clash.status_code == 422
    assert "LED panel" in clash.json()["detail"]
    # Rotation and brightness stay free.
    turned = display | {"width": 128, "height": 64, "rotation": 180}
    assert client.put("/api/display/settings", json=turned).status_code == 200


def test_missing_driver_keeps_the_service_running(
    make_boot: Callable[..., BootConfig], monkeypatch: pytest.MonkeyPatch
) -> None:
    boot = make_boot()
    with running(boot) as client:
        client.put("/api/display/panel", json=ENABLED)
    monkeypatch.setitem(sys.modules, "rgbmatrix", None)
    with restarted(boot) as client:
        status = client.get("/api/display/panel/status").json()
        assert status["state"] == "not_installed"
        assert "install.sh --with-matrix" in status["message"]
        assert status["active"] is None
        assert client.get("/api/display/frame.png").status_code == 200
        events = client.get("/api/events").json()
        assert any(e["kind"] == "display.panel" and e["level"] == "error" for e in events)


def test_running_panel_follows_the_main_display(make_boot: Callable[..., BootConfig]) -> None:
    boot = make_boot()
    with running(boot) as client:
        client.put("/api/display/panel", json=ENABLED)
    with restarted(boot) as client:
        panel = matrix()
        wait_for(lambda: len(panel.shown) >= 1)
        assert panel.shown[0].size == (128, 64)
        status = client.get("/api/display/panel/status").json()
        assert status["state"] == "running"
        assert status["restart_required"] is False
        assert status["active"]["chain_length"] == 2

        # Brightness is live (and redraws the current frame).
        display = client.get("/api/display/settings").json()
        client.put("/api/display/settings", json=display | {"brightness": 25})
        wait_for(lambda: panel.brightness == 25)

        # The test pattern is an app switch: the panel follows.
        shown = len(panel.shown)
        assert client.post("/api/diagnostics/test-pattern", json={"duration_s": 5}).status_code
        wait_for(lambda: len(panel.shown) > shown)

        # Colour is live; driver options are recorded as needing a restart.
        settings = client.get("/api/display/panel").json()
        colour = settings | {"colour": {"red": 50, "green": 100, "blue": 100, "gamma": 1.0}}
        client.put("/api/display/panel", json=colour)
        assert client.get("/api/display/panel/status").json()["restart_required"] is False
        client.put("/api/display/panel", json=colour | {"gpio_slowdown": 4, "pwm_bits": 8})
        status = client.get("/api/display/panel/status").json()
        assert status["restart_reasons"] == ["gpio_slowdown", "pwm_bits"]
        assert status["state"] == "running"

        # Off blanks the panel without stopping the driver.
        client.put("/api/display/panel", json=colour | {"enabled": False})
        wait_for(lambda: panel.shown[-1].getbbox() is None)
        status = client.get("/api/display/panel/status").json()
        assert (status["state"], status["restart_required"]) == ("disabled", False)
        client.put("/api/display/panel", json=colour)
        wait_for(lambda: panel.shown[-1].getbbox() is not None)
    assert panel.calls[-2:] == ["Clear", "SwapOnVSync"]  # shutdown blanks the panel


def test_driver_failure_is_reported(make_boot: Callable[..., BootConfig]) -> None:
    boot = make_boot()
    with running(boot) as client:
        client.put("/api/display/panel", json=ENABLED)
    fake_rgbmatrix.RGBMatrix.fail_with = "Invalid number or rows per panel"
    with restarted(boot) as client:
        status = client.get("/api/display/panel/status").json()
        assert status["state"] == "error"
        assert "Invalid number or rows per panel" in status["message"]


def test_root_without_user_refuses_the_driver(make_boot: Callable[..., BootConfig]) -> None:
    boot = make_boot()
    with running(boot) as client:
        client.put("/api/display/panel", json=ENABLED)
        hub_of(client).panel.refuse("started as root without --user")
        status = client.get("/api/display/panel/status").json()
        assert (status["state"], status["message"]) == ("error", "started as root without --user")


def test_restart(client: TestClient) -> None:
    assert client.post("/api/system/restart", json={}).status_code == 409
    calls: list[str] = []
    client.app.state.restart = lambda: calls.append("restart")  # type: ignore[attr-defined]
    response = client.post("/api/system/restart", json={})
    assert response.status_code == 202
    assert response.json() == {"restarting": True}
    assert calls == ["restart"]


def test_backup_carries_the_panel(client: TestClient) -> None:
    client.put("/api/display/panel", json=ENABLED | {"gpio_slowdown": 3})
    backup = client.get("/api/settings/backup").json()
    assert backup["panel"]["gpio_slowdown"] == 3
    restored = client.post("/api/settings/restore", json=backup)
    assert restored.status_code == 200, restored.text
    mismatched = backup | {"display": backup["display"] | {"width": 64}}
    assert client.post("/api/settings/restore", json=mismatched).status_code == 422
    del backup["panel"]  # backups from before the panel driver still restore
    assert client.post("/api/settings/restore", json=backup).status_code == 200
    assert client.get("/api/display/panel").json()["enabled"] is False
