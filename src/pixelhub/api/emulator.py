"""Device previews on ``/ws/display``: ``?target=<id>`` and ``?profile=<id>`` (read-only).

Frames are what the display shows: upright at its logical size, in its render
profile, and quantised through its pixel format (an e-paper preview is black
and white). The hello says what kind of display it is, so the emulator can draw
paper, an LCD bezel or LEDs. Input is not accepted here: operators send it
through the management API with a session.
"""

from __future__ import annotations

import asyncio
import secrets
from typing import TYPE_CHECKING, Any

from starlette.websockets import WebSocketDisconnect

from pixelhub.api.schemas import PROTOCOL_VERSION
from pixelhub.devices.encode import quantise
from pixelhub.devices.profiles import UnknownProfileError, parse_profile, render_profile_for
from pixelhub.devices.targets import FollowMain, ShowApp, StoredTarget, TargetSettings
from pixelhub.engine.tasks import cancel_and_wait

if TYPE_CHECKING:
    from starlette.datastructures import QueryParams
    from starlette.websockets import WebSocket

    from pixelhub.core.hub import Hub
    from pixelhub.core.targets import TargetRuntime
    from pixelhub.devices.capabilities import PixelFormat


class PreviewError(ValueError):
    pass


def _orientation(params: QueryParams, default: int) -> int:
    raw = params.get("o")
    if raw is None:
        return default
    if raw not in ("0", "90", "180", "270"):
        raise PreviewError("o must be 0, 90, 180 or 270")
    return int(raw)


def preview_target(hub: Hub, params: QueryParams) -> StoredTarget:
    """A display described by ``profile`` (and ``o``, ``app``) that exists only for a preview."""
    try:
        profile = parse_profile(params.get("profile", ""))
    except UnknownProfileError as exc:
        raise PreviewError(str(exc)) from exc
    app = params.get("app") or None
    if app is not None and app not in hub.registry.apps:
        raise PreviewError(f"unknown app {app!r}")
    return StoredTarget(
        id=f"virt_{secrets.token_hex(6)}",
        name=profile.label,
        kind="virtual",
        profile=profile.id,
        capabilities=profile.capabilities,
        settings=TargetSettings(orientation=_orientation(params, profile.orientation)),
        assignment=ShowApp(app=app) if app else FollowMain(),
    )


def display_info(hub: Hub, runtime: TargetRuntime) -> dict[str, Any]:
    target, caps = runtime.target, runtime.capabilities
    fmt = hub.devices.choice(runtime).format
    return {
        "id": target.id if runtime in hub.targets.all() else None,
        "name": target.name,
        "kind": target.kind,
        "model": caps.model,
        "technology": caps.technology,
        "colour": caps.colour,
        "render_profile": render_profile_for(caps),
        "orientation": target.settings.orientation,
        "native_width": caps.native_width,
        "native_height": caps.native_height,
        "pixel_format": fmt,
        "min_refresh_interval_s": caps.min_refresh_interval_s,
        "touch": caps.touch is not None,
    }


async def stream_runtime(websocket: WebSocket, hub: Hub, runtime: TargetRuntime) -> None:
    """Hello, then the newest frame on every change (a slow client skips frames)."""
    disconnected = asyncio.create_task(_drain(websocket))
    info = display_info(hub, runtime)
    fmt: PixelFormat = info["pixel_format"]
    hello: dict[str, Any] | None = None
    try:
        while not runtime.removed:
            seen = runtime.frames.value
            frame = runtime.latest
            if frame is not None:
                brightness = hub.devices.brightness(runtime)
                current = {
                    "type": "hello",
                    "protocol": PROTOCOL_VERSION,
                    "width": frame.width,
                    "height": frame.height,
                    "app": runtime.app,
                    "brightness": hub.display.value.brightness
                    if brightness is None
                    else brightness,
                    "display": info,
                }
                if current != hello:
                    hello = current
                    await websocket.send_json(hello)
                await websocket.send_bytes(quantise(frame.to_image(), fmt).tobytes())
            changed = asyncio.ensure_future(runtime.frames.wait_change(seen))
            try:
                await asyncio.wait({changed, disconnected}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                changed.cancel()
            if disconnected.done():
                return
        await websocket.close(code=1001, reason="display removed")
    except WebSocketDisconnect:
        return
    finally:
        await cancel_and_wait(disconnected)


async def _drain(websocket: WebSocket) -> None:
    while (await websocket.receive())["type"] != "websocket.disconnect":
        pass
