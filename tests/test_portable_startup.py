"""Ordinary server startup must not depend on Unix identity support."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from http.client import HTTPConnection
from typing import TYPE_CHECKING

import pytest

from pixelhub import __version__, cli, privileges
from pixelhub.privileges import PrivilegeError
from pixelhub.settings import PanelSettings
from tests.integrations.mqtt_helpers import free_port

if TYPE_CHECKING:
    from pathlib import Path

    from pixelhub.core.hub import Hub


def test_privilege_module_imports_without_unix_modules() -> None:
    # Limit platform simulation to this import in a fresh process. All OS changes
    # are in-memory changes in that process, never actual user or group changes.
    script = """
import dataclasses, os, sys
sys.modules["pwd"] = None
for name in ("geteuid", "getgroups", "getgrouplist", "setgroups", "setegid", "seteuid"):
    if hasattr(os, name):
        delattr(os, name)
sys.platform = "win32"
from pixelhub import privileges
assert privileges.effective_uid() is None
try:
    privileges.lookup_user("someone")
except privileges.PrivilegeError:
    pass
else:
    raise AssertionError("identity transition was allowed")
"""
    subprocess.run([sys.executable, "-c", script], check=True, timeout=15)


def test_no_unix_identity_refuses_panel_and_user_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(os, "geteuid", raising=False)
    assert cli._service_user(argparse.Namespace(user=None, allow_root=False)) is None
    for args in (
        argparse.Namespace(user="example", allow_root=False),
        argparse.Namespace(user=None, allow_root=True),
    ):
        with pytest.raises(PrivilegeError, match="Linux"):
            cli._service_user(args)

    messages: list[str] = []

    class Panel:
        settings = PanelSettings(enabled=True)

        def initialise(self) -> None:
            pytest.fail("must not attempt to initialise a local HUB75 panel")

        def refuse(self, message: str) -> None:
            messages.append(message)

    class Host:
        panel = Panel()

    hub: Hub = Host()  # type: ignore[assignment]
    cli._start_panel(hub, None, allow_root=False)
    assert len(messages) == 1
    assert "Linux" in messages[0]
    assert privileges.running_as()


def test_server_starts_and_answers_http(tmp_path: Path) -> None:
    """Run the real CLI with a fresh store and no panel, including on Windows CI."""
    port = free_port()
    args = [
        sys.executable,
        "-m",
        "pixelhub",
        "--data-dir",
        str(tmp_path / "boot"),
        "run",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    ]
    with subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as server:
        try:
            deadline = time.monotonic() + 25
            while True:
                if server.poll() is not None:
                    assert server.stderr is not None
                    tail = server.stderr.read().decode(errors="replace")[-800:]
                    pytest.fail(f"Server stopped during startup: {tail}")
                conn = HTTPConnection("127.0.0.1", port, timeout=3)
                try:
                    conn.request("GET", "/api/health")
                    response = conn.getresponse()
                    assert response.status == 200
                    assert json.loads(response.read())["version"] == __version__
                    break
                except ConnectionRefusedError:
                    assert time.monotonic() < deadline, "server did not start in time"
                    time.sleep(0.05)
                finally:
                    conn.close()
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    raise
