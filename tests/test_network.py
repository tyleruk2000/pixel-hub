"""The public address (setting, bind address, detection, containers), quiet access logs,
restart supervision and the network settings API."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from pixelhub import cli
from pixelhub.net import address
from pixelhub.net.accesslog import QuietAccessFilter
from pixelhub.net.address import in_container, resolve
from pixelhub.net.settings import NetworkSettings
from tests.apiclient import running

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pixelhub.config import BootConfig


def test_the_setting_wins() -> None:
    anywhere = "0.0.0.0"  # noqa: S104 - compared, not bound
    found = resolve(
        "http://pixelhub.local:8080", anywhere, 8080, lan_address="10.0.0.2", container=True
    )
    assert (found.url, found.source) == ("http://pixelhub.local:8080", "setting")


def test_bind_and_detected_addresses() -> None:
    assert resolve("", "192.168.1.9", 8080, lan_address=None, container=False).url == (
        "http://192.168.1.9:8080"
    )
    local = resolve("", "127.0.0.1", 8080, lan_address="10.0.0.2", container=False)
    assert (local.url, local.source) == ("http://127.0.0.1:8080", "local")
    detected = resolve("", "0.0.0.0", 80, lan_address="10.0.0.2", container=False)  # noqa: S104
    assert (detected.url, detected.source, detected.host_port) == (
        "http://10.0.0.2",
        "detected",
        "10.0.0.2",
    )
    v6 = resolve("", "::", 8080, lan_address="fd00::5", container=False)
    assert v6.url == "http://[fd00::5]:8080"
    nothing = resolve("", "0.0.0.0", 8080, lan_address=None, container=False)  # noqa: S104
    assert nothing.source == "local"


def test_in_a_container_the_bridge_address_is_never_offered() -> None:
    found = resolve("", "0.0.0.0", 8080, lan_address="172.17.0.2", container=True)  # noqa: S104
    assert (found.url, found.source, found.host_port) == (None, "container", None)


def test_container_detection(tmp_path: Path) -> None:
    assert in_container(tmp_path, {}) is False
    (tmp_path / "proc" / "1").mkdir(parents=True)
    (tmp_path / "proc" / "1" / "cgroup").write_text("0::/init.scope\n")
    assert in_container(tmp_path, {}) is False
    (tmp_path / "proc" / "1" / "cgroup").write_text("0::/system.slice/docker-abc.scope\n")
    assert in_container(tmp_path, {}) is True
    assert in_container(tmp_path / "none", {"container": "podman"}) is True
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / ".dockerenv").touch()
    assert in_container(tmp_path / "other", {}) is True


def test_public_url_validation() -> None:
    assert NetworkSettings(public_url=" http://pixelhub.local:8080/ ").public_url == (
        "http://pixelhub.local:8080"
    )
    for bad in ("pixelhub.local", "ftp://x", "http://x/path", "http://x:99999"):
        with pytest.raises(ValidationError):
            NetworkSettings(public_url=bad)


def _access(path: str, status: int) -> logging.LogRecord:
    return logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5", "GET", path, "1.1", status), None,
    )  # fmt: skip


def test_quiet_access_log() -> None:
    quiet = QuietAccessFilter()
    assert quiet.filter(_access("/api/health", 200)) is False
    assert quiet.filter(_access("/api/device/v1/frame?seq=3", 304)) is False
    assert quiet.filter(_access("/api/device/v1/status", 204)) is False
    assert quiet.filter(_access("/api/device/v1/frame", 401)) is True  # errors stay
    assert quiet.filter(_access("/api/health", 500)) is True
    assert quiet.filter(_access("/api/apps", 200)) is True


def test_restart_supervisor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.setattr(address, "in_container", lambda: True)
    monkeypatch.setattr("os.getpid", lambda: 1)
    assert cli.restart_supervisor() == "container"
    monkeypatch.setattr("os.getpid", lambda: 4242)
    assert cli.restart_supervisor() is None  # a shell in a container: nothing restarts us
    monkeypatch.setenv("INVOCATION_ID", "abc")
    assert cli.restart_supervisor() == "systemd"


def test_network_api(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot(host="0.0.0.0")) as client:  # noqa: S104
        network = client.get("/api/settings/network").json()
        assert network["settings"] == {"public_url": "", "flasher_url": ""}
        assert network["restart"] is None
        assert network["address"]["source"] in {"detected", "container", "local"}
        body = {"public_url": "http://pixelhub.local:8080", "flasher_url": "https://flash.example"}
        updated = client.put("/api/settings/network", json=body).json()
        assert updated["address"]["url"] == "http://pixelhub.local:8080"
        assert updated["settings"]["flasher_url"] == "https://flash.example"
        bad = client.put("/api/settings/network", json={"public_url": "nope"})
        assert bad.status_code == 422
        events = [e["message"] for e in client.get("/api/events").json()]
        assert "Network settings saved" in events
