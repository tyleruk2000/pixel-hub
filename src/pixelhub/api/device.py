"""The device API, ``/api/device/v1`` (docs/display-protocol.md): HTTP endpoints.

Separate from the management API: no cookies, no CSRF checks (devices send no
``Origin``), JSON errors with a stable ``code``, small body limits, per-device
rate limits. A device token is accepted here and nowhere else.
"""

from __future__ import annotations

import math
import re
import zlib
from typing import TYPE_CHECKING

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from pixelhub.api.deps import HubDep, client_id
from pixelhub.devices.protocol import (
    BASE_PATH,
    REGISTER_BODY_LIMIT,
    SMALL_BODY_LIMIT,
    ProtocolError,
    load_json,
    parse_input,
    parse_status,
)

if TYPE_CHECKING:
    from typing import Any

    from pixelhub.core.targets import TargetRuntime
    from pixelhub.devices.link import PulledFrame

router = APIRouter(prefix=BASE_PATH, tags=["device protocol"])

RANGE = re.compile(r"^bytes=(\d{1,10})-$")
OCTETS = "application/octet-stream"


def error_response(exc: ProtocolError) -> JSONResponse:
    body: dict[str, Any] = {"detail": exc.detail, "code": exc.code}
    headers: dict[str, str] = {}
    if exc.retry_after is not None:
        seconds = max(1, math.ceil(exc.retry_after))
        body["retry_after_s"] = seconds
        headers["Retry-After"] = str(seconds)
    return JSONResponse(body, status_code=exc.status, headers=headers)


async def protocol_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ProtocolError)  # noqa: S101 - registered for this type
    return error_response(exc)


async def _json_body(request: Request, limit: int) -> dict[str, Any]:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise ProtocolError(415, "unsupported_media_type", "send Content-Type: application/json")
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise ProtocolError(413, "too_large", f"body larger than {limit} bytes")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise ProtocolError(413, "too_large", f"body larger than {limit} bytes")
    return load_json(bytes(body), limit)


def _device(request: Request, hub: HubDep) -> TargetRuntime:
    return hub.devices.authenticate(request.headers.get("authorization"), client_id(request))


def _config_header(runtime: TargetRuntime) -> dict[str, str]:
    return {"X-PixelHub-Config-Version": str(runtime.target.config_version)}


@router.get("/info")
async def info(hub: HubDep) -> JSONResponse:
    """Public: confirms a discovered or typed URL is a PixelHub server (§11)."""
    return JSONResponse(hub.devices.info())


@router.post("/register", status_code=201)
async def register(request: Request, hub: HubDep) -> JSONResponse:
    """Start pairing (§3.3). Unauthenticated, rate-limited, capped."""
    body = await _json_body(request, REGISTER_BODY_LIMIT)
    return JSONResponse(hub.devices.register(body, client_id(request)), status_code=201)


@router.get("/pairing/{pairing_id}")
async def pairing(pairing_id: str, request: Request, hub: HubDep) -> JSONResponse:
    """Poll a registration with its poll secret; the token is delivered exactly once (§3.4)."""
    scheme, _, secret = request.headers.get("authorization", "").partition(" ")
    supplied = secret.strip() if scheme.lower() == "bearer" else None
    result = await hub.devices.poll(pairing_id[:64], supplied or None, client_id(request))
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.post("/capabilities", status_code=204)
async def capabilities(request: Request, hub: HubDep) -> Response:
    runtime = _device(request, hub)
    hub.devices.limit(runtime, "capabilities")
    body = await _json_body(request, REGISTER_BODY_LIMIT)
    await hub.devices.refresh_capabilities(runtime, body)
    return Response(status_code=204, headers=_config_header(runtime))


@router.get("/config")
async def config(request: Request, hub: HubDep) -> Response:
    runtime = _device(request, hub)
    hub.devices.limit(runtime, "config")
    etag = f'"c{runtime.target.config_version}"'
    headers = {"ETag": etag, **_config_header(runtime), "Cache-Control": "no-store"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return JSONResponse(hub.devices.config_document(runtime), headers=headers)


def _frame_headers(frame: PulledFrame, next_poll: int, runtime: TargetRuntime) -> dict[str, str]:
    rendered = frame.rendered_at.isoformat(timespec="seconds").replace("+00:00", "Z")
    return {
        "ETag": frame.etag,
        "X-PixelHub-Frame-Id": str(frame.frame_id),
        "X-PixelHub-Next-Poll": str(next_poll),
        "X-PixelHub-Rendered-At": rendered,
        "Cache-Control": "no-store",
        **_config_header(runtime),
    }


@router.get("/frame")
async def frame(request: Request, hub: HubDep) -> Response:
    """The device's current frame (§5.1): 304 when unchanged, one byte range on request."""
    runtime = _device(request, hub)
    hub.devices.limit(runtime, "frame")
    pulled, next_poll, force = hub.devices.pull(runtime)
    headers = _frame_headers(pulled, next_poll, runtime)
    if request.headers.get("if-none-match") == pulled.etag and not force:
        return Response(status_code=304, headers=headers)
    headers.update(
        {
            "X-PixelHub-Format": pulled.format,
            "X-PixelHub-Width": str(pulled.width),
            "X-PixelHub-Height": str(pulled.height),
            "X-PixelHub-Stride": str(len(pulled.payload) // pulled.height),
            "X-PixelHub-Compression": pulled.compression,
            "X-PixelHub-Uncompressed-Length": str(len(pulled.payload)),
            "X-PixelHub-CRC32": f"{zlib.crc32(pulled.payload):08x}",
            "X-PixelHub-Refresh": "full" if pulled.full_refresh else "partial",
            "Accept-Ranges": "bytes",
        }
    )
    data = pulled.data
    match = RANGE.match(request.headers.get("range", ""))
    if_range = request.headers.get("if-range")
    if match and (if_range is None or if_range == pulled.etag) and int(match[1]) < len(data):
        start = int(match[1])
        headers["Content-Range"] = f"bytes {start}-{len(data) - 1}/{len(data)}"
        return Response(data[start:], status_code=206, media_type=OCTETS, headers=headers)
    return Response(data, media_type=OCTETS, headers=headers)


@router.post("/status", status_code=204)
async def status(request: Request, hub: HubDep) -> Response:
    runtime = _device(request, hub)
    hub.devices.limit(runtime, "status")
    body = await _json_body(request, SMALL_BODY_LIMIT)
    try:
        report = parse_status(body)
    except ValidationError as exc:
        raise ProtocolError(422, "bad_status", _first(exc)) from exc
    await hub.devices.status(runtime, report)
    return Response(status_code=204, headers=_config_header(runtime))


@router.post("/input", status_code=204)
async def device_input(request: Request, hub: HubDep) -> Response:
    runtime = _device(request, hub)
    hub.devices.limit(runtime, "input_messages")
    body = await _json_body(request, SMALL_BODY_LIMIT)
    try:
        batch = parse_input(body)
    except ValidationError as exc:
        raise ProtocolError(422, "bad_input", _first(exc)) from exc
    headers = _config_header(runtime)
    if await hub.devices.input(runtime, batch, wait=True):
        # A device that posts input after its frame should look again this soon (§9.1).
        headers["X-PixelHub-Next-Poll"] = str(hub.devices.quick_poll(runtime))
    return Response(status_code=204, headers=headers)


@router.post("/unpair", status_code=204)
async def unpair(request: Request, hub: HubDep) -> Response:
    """A device being factory-reset forgets itself (§3.5)."""
    runtime = _device(request, hub)
    await _json_body(request, SMALL_BODY_LIMIT)
    await hub.devices.revoke(runtime.id, "unpaired itself")
    return Response(status_code=204)


def _first(exc: ValidationError) -> str:
    error = exc.errors()[0]
    where = ".".join(str(p) for p in error["loc"]) or "body"
    return f"{where}: {error['msg']}"[:200]
