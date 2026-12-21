"""Exercise both CLI transports against the server without an external listener."""

from __future__ import annotations

import json
from contextlib import ExitStack
from typing import TYPE_CHECKING, Any
from unittest.mock import Mock

import httpx
import pytest
from PIL import Image

from pixelhub.cli import main
from pixelhub.devices.virtual import PullResult, VirtualDevice
from pixelhub.devices.wsclient import WebSocketClient
from tests.apiclient import running
from tests.devicekit import Transport, caps, device_http, pair

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pixelhub.config import BootConfig


def test_final_failed_pull_reports_failure_without_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    with httpx.Client() as http:
        device = VirtualDevice(http, caps("eink-792x272"), sleep=sleeps.append)
        wake = Mock(side_effect=httpx.ReadTimeout("no response"))
        monkeypatch.setattr(VirtualDevice, "wake", wake)
        with pytest.raises(ConnectionError, match="no response"):
            device.run_pull(1, lambda _: pytest.fail("no frames expected"))
        assert sleeps == []


def test_pull_retries_and_accepts_unchanged_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    frames: list[PullResult] = []
    unchanged = PullResult(304, None, 300, None, False)
    with httpx.Client() as http:
        device = VirtualDevice(http, caps("eink-792x272"), sleep=sleeps.append)
        wake = Mock(side_effect=[httpx.ReadTimeout("no response"), unchanged])
        monkeypatch.setattr(VirtualDevice, "wake", wake)
        device.run_pull(2, frames.append)
        assert frames == [unchanged]
        assert sleeps == [60]


@pytest.mark.parametrize(("profile", "mode"), [("eink-792x272", "pull"), ("lcd-800x480", "push")])
def test_cli_renders_and_forgets_revoked_pairing(
    make_boot: Callable[..., BootConfig],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    *,
    profile: str,
    mode: str,
) -> None:
    state = tmp_path / "state.json"
    args = [
        "virtual-device",
        "--server",
        "http://testserver",
        "--profile",
        profile,
        "--state",
        str(state),
        "--out",
        str(tmp_path),
        "--frames",
        "1",
    ]
    with running(make_boot()) as client, ExitStack() as stack:
        device, target_id = pair(client, profile, state_file=state)
        assert device.pairing is not None
        token = device.pairing.token
        device.http.close()
        connections = iter([device_http(client), device_http(client)])
        monkeypatch.setattr(httpx, "Client", lambda **_kw: next(connections))

        def connect(url: str, **kwargs: Any) -> Transport:
            assert url == "ws://testserver/api/device/v1/ws"
            assert kwargs["headers"] == {"Authorization": f"Bearer {token}"}
            ws = client.websocket_connect(
                "/api/device/v1/ws", headers=kwargs["headers"], subprotocols=kwargs["subprotocols"]
            )
            return Transport(stack.enter_context(ws))

        monkeypatch.setattr(WebSocketClient, "connect", connect)
        assert main(args) == 0
        text = capsys.readouterr().out
        assert f"Test display: {mode}," in text
        assert token not in text
        [frame] = tmp_path.glob("frame-*.png")
        with Image.open(frame) as image:
            assert image.size == (caps(profile).native_width, caps(profile).native_height)
        assert client.post(f"/api/targets/{target_id}/revoke", json={}).is_success
        assert main(args) == 3
        assert "Unpaired by the server" in capsys.readouterr().out
        assert not state.exists()


def test_saved_pairing_checks_server_before_sending_any_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:

    state = tmp_path / "paired.json"
    state.write_text(
        json.dumps(
            {
                "server": "http://testserver",
                "server_id": "old-server",
                "token": "saved-test-token",
                "device_key": "test-key",
                "name": "Desk",
            }
        )
    )
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        assert "authorization" not in request.headers
        return httpx.Response(200, json={"server_id": "new-server"})

    http = httpx.Client(base_url="http://testserver", transport=httpx.MockTransport(respond))
    monkeypatch.setattr(httpx, "Client", lambda **_kw: http)
    assert main(["virtual-device", "--server", "http://testserver", "--state", str(state)]) == 1
    assert calls == ["/api/device/v1/info"]
    assert state.exists()
    assert "not the one paired" in capsys.readouterr().err
