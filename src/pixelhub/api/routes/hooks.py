"""Inbound webhooks: ``POST /api/hooks/<id>``, authenticated by the hook's own token.

No session cookie and no CSRF check (the caller is another system); the token
travels in the ``X-PixelHub-Token`` header or, for senders that cannot set
headers, the ``token`` query parameter. Bodies are JSON or ``text/plain`` and at
most 64 KB; each hook is rate limited. The token reaches nothing but its hook.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Path, Query, Request, status

from pixelhub.api.deps import HubDep
from pixelhub.integrations.custom.webhooks import MAX_BODY, Outcome
from pixelhub.sdk.sources import SOURCE_ID_PATTERN

router = APIRouter(prefix="/api/hooks", tags=["webhooks"])

_ERRORS = {
    Outcome.UNKNOWN: (status.HTTP_404_NOT_FOUND, "no such webhook"),
    Outcome.FORBIDDEN: (status.HTTP_403_FORBIDDEN, "wrong or missing token"),
    Outcome.TOO_LARGE: (status.HTTP_413_CONTENT_TOO_LARGE, f"body larger than {MAX_BODY} bytes"),
    Outcome.INVALID: (
        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        "send JSON (application/json) or text/plain in UTF-8",
    ),
}


async def _read_capped(request: Request) -> bytes | None:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            return None
    return bytes(body)


@router.post("/{hook_id}", status_code=status.HTTP_202_ACCEPTED)
async def deliver(
    request: Request,
    hub: HubDep,
    hook_id: Annotated[str, Path(pattern=SOURCE_ID_PATTERN)],
    x_pixelhub_token: Annotated[str | None, Header(max_length=128)] = None,
    token: Annotated[str | None, Query(max_length=128)] = None,
) -> dict[str, str]:
    body = await _read_capped(request)
    if body is None:
        outcome = Outcome.TOO_LARGE
    else:
        outcome = hub.integrations.deliver(
            hook_id, x_pixelhub_token or token, body, request.headers.get("content-type", "")
        )
    if outcome is Outcome.ACCEPTED:
        return {"status": "accepted"}
    if outcome is Outcome.RATE_LIMITED:
        retry = max(1, round(hub.integrations.webhooks.retry_after(hook_id)))
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too many deliveries; slow down",
            headers={"Retry-After": str(retry)},
        )
    code, detail = _ERRORS[outcome]
    raise HTTPException(code, detail)
