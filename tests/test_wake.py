"""Local manual requests only. No test broadcasts onto a real network."""

from __future__ import annotations

import asyncio
import socket
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from pixelhub.apps.wake import WakeApp, WakeConfig, _broadcast
from pixelhub.sdk import (
    ActionError,
    AppContext,
    Canvas,
    Preferences,
    RenderContext,
    RenderProfile,
    UpdateContext,
)
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 12, 18, 17, 32, tzinfo=UTC)
MAC = "02:23:45:67:89:AB"


def act(app: WakeApp, source: str = "api") -> None:
    ctx = AppContext(NOW, Preferences(), lambda: None, source=source)
    asyncio.run(app.on_action("wake", ctx))


@pytest.mark.parametrize(
    "invalid",
    [
        "ff:ff:ff:ff:ff:ff",
        "00:00:00:00:00:00",
        "01:00:00:00:00:01",
        "host",
        "012345",
        "02:23:45:67:89:AB:00",
    ],
)
def test_invalid_mac(invalid: str) -> None:
    with pytest.raises(ValidationError):
        WakeConfig(mac=invalid)


def test_manual_send_only_and_cooldown() -> None:
    app = WakeApp(WakeConfig(mac=MAC.lower().replace(":", "-"), source="local"))
    assert app.config.mac == MAC
    with patch("pixelhub.apps.wake._broadcast") as send:
        asyncio.run(app.start(AppContext(NOW, Preferences(), lambda: None)))
        asyncio.run(app.update(UpdateContext(NOW, lambda: None)))
        app.render(Canvas(64, 32), RenderContext(NOW, 64, 32, 100, lambda: None))
        for source in ["dashboard", "mqtt", "input", "start"]:
            with pytest.raises(ActionError):
                act(app, source)
        send.assert_not_called()
        act(app)
        with pytest.raises(ActionError):
            act(app)
        send.assert_called_once_with(MAC)
    assert MAC not in str(app.state())
    assert app.state()["last_request"] == NOW.isoformat()
    assert app.state()["online"] is None


def test_fixed_packet_and_destination() -> None:
    with patch("pixelhub.apps.wake.socket.socket") as sock:
        _broadcast(MAC)
        udp = sock.return_value.__enter__.return_value
        udp.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        udp.sendto.assert_called_once_with(
            b"\xff" * 6 + bytes.fromhex("0223456789ab") * 16, ("255.255.255.255", 9)
        )


def test_missing_target_and_simulation_cannot_send() -> None:
    with patch("pixelhub.apps.wake._broadcast") as send:
        live = WakeApp(WakeConfig(source="local"))
        assert not live.state()["can_wake"]
        with pytest.raises(ActionError):
            act(live)
        simulated = WakeApp(WakeConfig())
        act(simulated)
        assert simulated.state()["simulated"]
        send.assert_not_called()
        send.side_effect = OSError("unavailable")
        failed = WakeApp(WakeConfig(mac=MAC, source="local"))
        with pytest.raises(ActionError):
            act(failed)
        assert failed.state()["last_request"] is None


@pytest.mark.parametrize(
    ("width", "height", "profile"),
    [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (792, 272, RenderProfile.EINK),
        (800, 480, RenderProfile.COLOUR),
        (240, 536, RenderProfile.COLOUR),
    ],
)
@pytest.mark.parametrize("demo", [False, True])
def test_golden(
    width: int, height: int, profile: RenderProfile, demo: bool, tmp_path: Path
) -> None:
    app = WakeApp(WakeConfig(name="Studio PC", source="simulated" if demo else "local", mac=MAC))
    if demo:
        act(app)
    canvas = Canvas(width, height)
    app.render(canvas, RenderContext(NOW, width, height, 100, lambda: None, profile=profile))
    assert_golden(canvas.image, f"wake_{'sim' if demo else 'ready'}_{width}x{height}", tmp_path)


@pytest.mark.parametrize("failed", [False, True])
def test_wake_setup_or_send_failure(tmp_path: Path, failed: bool) -> None:
    app = WakeApp(WakeConfig(name="Studio PC", source="local", mac=MAC if failed else ""))
    if failed:
        with (
            patch("pixelhub.apps.wake._broadcast", side_effect=OSError("private")),
            pytest.raises(ActionError),
        ):
            act(app)
        assert app.state()["send_failed"] is True
    assert app.state()["online"] is None
    for width, height, profile in [
        (240, 536, RenderProfile.COLOUR),
        (128, 64, RenderProfile.MATRIX),
    ]:
        canvas = Canvas(width, height)
        app.render(canvas, RenderContext(NOW, width, height, 100, lambda: None, profile=profile))
        assert_golden(
            canvas.image, f"wake_{'failed' if failed else 'setup'}_{width}x{height}", tmp_path
        )


def test_failed_send_clears_on_retry_and_keeps_power_unknown() -> None:
    app = WakeApp(WakeConfig(source="local", mac=MAC))
    with (
        patch("pixelhub.apps.wake._broadcast", side_effect=[OSError("private"), None]),
        patch("pixelhub.apps.wake.time") as clock,
    ):
        clock.monotonic.return_value = 1
        with pytest.raises(ActionError):
            act(app)
        assert app.state()["send_failed"]
        assert "private" not in str(app.state())
        clock.monotonic.return_value = 12
        act(app)
    assert not app.state()["send_failed"]
    assert app.state()["last_request"] == NOW.isoformat()
    assert app.state()["online"] is None
