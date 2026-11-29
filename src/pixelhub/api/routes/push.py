"""Push keys: the easiest way for anything to put something on a display.

* ``POST /api/push/<key>``: a value, text, level, progress or a short list for
  tiles (JSON, a form, or plain text).
* ``POST /api/notify``: raise an event through the triggers, with the same model
  and limits as ``POST /api/events`` (the key must allow notifications).
* ``POST /api/goto/<app>``: show an app now, as *Show now* does (the key must
  allow display control; off by default).

No session cookie and no CSRF check (the caller is another system): the key's
token travels in ``X-PixelHub-Token``, ``Authorization: Bearer`` or, for senders
that cannot set headers, the ``token`` query parameter. Bodies are at most
``MAX_PUSH_BODY`` bytes; each key shares one rate limit across the three
endpoints. The token reaches nothing else.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Path, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pixelhub.api.deps import HubDep
from pixelhub.core.hub import Hub
from pixelhub.integrations.custom.push import (
    MAX_PUSH_BODY,
    MAX_TTL_S,
    PushError,
    decode_fields,
    first_error,
    parse_push,
)
from pixelhub.integrations.custom.webhooks import Outcome
from pixelhub.integrations.settings import PushSource
from pixelhub.scheduler.interruptions import Outcome as EventOutcome
from pixelhub.sdk.events import (
    EVENT_KIND_PATTERN,
    MAX_DETAIL,
    MAX_HOLD_SECONDS,
    MAX_TITLE,
    AppEvent,
    Priority,
)
from pixelhub.sdk.manifest import APP_ID_PATTERN
from pixelhub.sdk.sources import SOURCE_ID_PATTERN

router = APIRouter(prefix="/api", tags=["push"])

PUSH_SOURCE = "push"
"""The event source of notifications (match it in a trigger)."""


class NotifyIn(BaseModel):
    """``POST /api/notify``: an event, validated like ``POST /api/events``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    title: str = Field(min_length=1, max_length=MAX_TITLE)
    detail: str | None = Field(default=None, max_length=MAX_DETAIL)
    kind: str = Field(default="notify", pattern=EVENT_KIND_PATTERN, max_length=40)
    priority: Priority = 50
    hold_s: int | None = Field(default=None, ge=1, le=MAX_HOLD_SECONDS)
    dedupe_key: str | None = Field(default=None, min_length=1, max_length=60)
    clear: bool = False


class PushOut(BaseModel):
    status: Literal["accepted"] = "accepted"
    expires_at: str | None = None


class NotifyOut(BaseModel):
    outcome: EventOutcome


class GotoOut(BaseModel):
    status: Literal["shown"] = "shown"
    app: str


async def _read_capped(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_PUSH_BODY:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE, f"body larger than {MAX_PUSH_BODY} bytes"
            )
    return bytes(body)


def _token(header: str | None, authorization: str | None, query: str | None) -> str | None:
    if header:
        return header
    if authorization and authorization[:7].lower() == "bearer ":
        return authorization[7:].strip()
    return query


def _raise_for(outcome: Outcome, hub: Hub, key_id: str) -> None:
    if outcome is Outcome.ACCEPTED:
        return
    if outcome is Outcome.RATE_LIMITED:
        retry = max(1, round(hub.integrations.webhooks.retry_after(key_id)))
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too many requests; slow down",
            headers={"Retry-After": str(retry)},
        )
    if outcome is Outcome.UNKNOWN:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such push key")
    raise HTTPException(status.HTTP_403_FORBIDDEN, "wrong or missing token")


def _key(hub: Hub, token: str | None, scope: Literal["notify", "control"]) -> PushSource:
    """The push key behind ``token``, if it may do ``scope``, with one request spent."""
    key = hub.integrations.push_key(token)
    if key is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "wrong or missing token")
    allowed = key.allow_notify if scope == "notify" else key.allow_control
    if not allowed:
        what = "raise notifications" if scope == "notify" else "control the display"
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"this push key may not {what}")
    _raise_for(hub.integrations.webhooks.spend(key.id), hub, key.id)
    return key


Token = Annotated[str | None, Header(alias="X-PixelHub-Token", max_length=128)]
Authorization = Annotated[str | None, Header(max_length=160)]
TokenQuery = Annotated[str | None, Query(alias="token", max_length=128)]


@router.post("/push/{key_id}", status_code=status.HTTP_202_ACCEPTED)
async def push(
    request: Request,
    hub: HubDep,
    *,
    key_id: Annotated[str, Path(pattern=SOURCE_ID_PATTERN)],
    x_token: Token = None,
    authorization: Authorization = None,
    token: TokenQuery = None,
    ttl: Annotated[int | None, Query(ge=1, le=MAX_TTL_S)] = None,
) -> PushOut:
    """Store a value for tiles: ``value``, ``text``, ``title``, ``unit``, ``level``,
    ``progress``, ``items``, ``ttl``, ``icon``, ``data`` (docs/custom-sources.md);
    ``?ttl=`` sets the time to live for senders that only send a bare value."""
    body = await _read_capped(request)
    try:
        value = parse_push(body, request.headers.get("content-type", ""))
        if ttl is not None and value.ttl is None:
            value = value.model_copy(update={"ttl": ttl})
    except PushError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    secret = _token(x_token, authorization, token)
    _raise_for(hub.integrations.push(key_id, secret, value, len(body)), hub, key_id)
    stored = hub.integrations.webhooks.latest(key_id)
    expires = stored.value.get("expires_at") if stored and isinstance(stored.value, dict) else None
    return PushOut(expires_at=expires if isinstance(expires, str) else None)


@router.post("/notify")
async def notify(
    request: Request,
    hub: HubDep,
    x_token: Token = None,
    authorization: Authorization = None,
    token: TokenQuery = None,
) -> NotifyOut:
    """Raise ``push``/``<kind>`` (default ``notify``); the triggers decide what happens."""
    body = await _read_capped(request)
    key = _key(hub, _token(x_token, authorization, token), "notify")
    try:
        fields = decode_fields(body, request.headers.get("content-type", ""), text_field="title")
        if "title" not in fields and isinstance(fields.get("value"), str):
            fields["title"] = fields.pop("value")  # a bare JSON string
        note = NotifyIn.model_validate(fields)
    except (PushError, ValidationError) as exc:
        detail = str(exc) if isinstance(exc, PushError) else first_error(exc)
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail) from exc
    event = AppEvent(
        source=PUSH_SOURCE,
        kind=note.kind,
        priority=note.priority,
        title=note.title,
        detail=note.detail,
        hold_s=note.hold_s,
        dedupe_key=f"push:{key.id}:{note.dedupe_key or note.title}"[:80],
        clear=note.clear,
    )
    return NotifyOut(outcome=hub.app_event(event).outcome)


@router.post("/goto/{app_id}")
async def goto(
    hub: HubDep,
    app_id: Annotated[str, Path(pattern=APP_ID_PATTERN, max_length=40)],
    x_token: Token = None,
    authorization: Authorization = None,
    token: TokenQuery = None,
) -> GotoOut:
    """Show ``app_id`` now, until the next schedule boundary (like *Show now*)."""
    key = _key(hub, _token(x_token, authorization, token), "control")
    await hub.select_app(app_id)
    hub.events.emit("automation", f"Show now: {app_id} (push key {key.name!r})")
    return GotoOut(app=app_id)
