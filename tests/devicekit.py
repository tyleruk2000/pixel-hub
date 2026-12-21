"""Helpers for device protocol tests: the virtual device against the in-process app."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, ClassVar

import httpx

from pixelhub.devices.profiles import parse_profile
from pixelhub.devices.protocol import SUBPROTOCOL
from pixelhub.devices.virtual import VirtualDevice
from pixelhub.devices.wsclient import WebSocketClosedError
from pixelhub.sdk import AppManifest, AppPlugin, Canvas, InputEvent, NoConfig, RenderContext
from tests.apiclient import hub_of

if TYPE_CHECKING:
    from pathlib import Path

    from fastapi.testclient import TestClient
    from starlette.testclient import WebSocketTestSession

    from pixelhub.devices.capabilities import DisplayCapabilities


def device_http(client: TestClient) -> httpx.Client:
    """A client on the same app with no session cookie, as a device has."""
    return httpx.Client(transport=client._transport, base_url="http://testserver")


def caps(profile: str, **changes: Any) -> DisplayCapabilities:
    base = parse_profile(profile).capabilities
    return base.model_copy(update=changes) if changes else base


class Transport:
    """A ``WebSocketTestSession`` as the virtual device's transport."""

    def __init__(self, session: WebSocketTestSession) -> None:
        self.session = session

    def send_text(self, text: str) -> None:
        self.session.send_text(text)

    def receive(self) -> str | bytes:
        message = self.session.receive()
        if message["type"] == "websocket.close":
            raise WebSocketClosedError(message.get("code", 1000), message.get("reason", ""))
        text = message.get("text")
        if text is not None:
            return str(text)
        return bytes(message["bytes"])

    def receive_json(self) -> dict[str, Any]:
        value = self.receive()
        assert isinstance(value, str), value
        result: dict[str, Any] = json.loads(value)
        return result

    def close(self, code: int = 1000) -> None:
        self.session.close(code)


def close_code(transport: Transport) -> int:
    """Receive (and discard) until the server closes the socket; its close code."""
    try:
        while True:
            transport.receive()
    except WebSocketClosedError as closed:
        return closed.code


def pair(
    client: TestClient,
    profile: str,
    name: str = "Test display",
    *,
    state_file: Path | None = None,
    capabilities: DisplayCapabilities | None = None,
) -> tuple[VirtualDevice, str]:
    """Register, approve by code as the signed-in user, collect the token: (device, target id)."""
    device = VirtualDevice(
        device_http(client),
        capabilities or caps(profile),
        state_file=state_file,
        sleep=lambda _: None,
    )
    registration = device.register()
    response = client.post(
        "/api/devices/approve", json={"code": registration["code"], "name": name}
    )
    assert response.status_code == 200, response.text
    assert device.poll_pairing(registration)
    return device, response.json()["id"]


def ws_headers(device: VirtualDevice) -> dict[str, str]:
    assert device.pairing is not None
    return {"Authorization": f"Bearer {device.pairing.token}"}


def connect(client: TestClient, device: VirtualDevice) -> Any:
    return client.websocket_connect(
        "/api/device/v1/ws", headers=ws_headers(device), subprotocols=[SUBPROTOCOL]
    )


class CounterApp(AppPlugin[NoConfig]):
    """A white box whose position follows ``count``; ``next``/``previous`` input moves it."""

    manifest = AppManifest(id="counter", name="Counter", version="1.0.0", min_width=8, min_height=8)
    count: ClassVar[int] = 0
    inputs: ClassVar[list[InputEvent]] = []

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        x = 4 + (self.count * 12) % max(1, canvas.width - 16)
        canvas.rect(x, 4, 8, 8, (255, 255, 255), filled=True)

    def on_input(self, event: InputEvent) -> bool:
        type(self).inputs.append(event)
        if event.action in ("next", "previous"):
            type(self).count += 1 if event.action == "next" else -1
            return True
        return event.action == "home"  # handled, but nothing visible changes


def bump(client: TestClient, by: int = 1) -> None:
    """Change the counter app and re-render it (on the app's event loop)."""
    CounterApp.count += by
    runtime = hub_of(client).engine._runtimes["counter"]
    client.portal.call(runtime.request_render)  # type: ignore[union-attr]
