"""Request dependencies: the hub, the session, and cross-site request defences."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, status
from starlette.requests import HTTPConnection

from pixelhub.core.hub import Hub

SESSION_COOKIE = "pixelhub_session"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
SAME_SITE_FETCH = frozenset({"same-origin", "none"})


def get_hub(connection: HTTPConnection) -> Hub:
    hub: Hub = connection.app.state.hub
    return hub


HubDep = Annotated[Hub, Depends(get_hub)]


def client_id(connection: HTTPConnection) -> str:
    """The peer address for device rate limits and display status."""
    return connection.client.host if connection.client else "unknown"


def session_token(connection: HTTPConnection) -> str | None:
    return connection.cookies.get(SESSION_COOKIE)


def is_authenticated(connection: HTTPConnection, hub: Hub) -> bool:
    return hub.auth.sessions.valid(session_token(connection))


def require_session(connection: HTTPConnection, hub: HubDep) -> str:
    """The caller's session token; 401 without a valid one."""
    token = session_token(connection)
    if not hub.auth.sessions.valid(token):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "management session required",
        )
    assert token is not None  # noqa: S101 - valid() rejects None
    return token


def same_origin(origin: str, connection: HTTPConnection) -> bool:
    """Compare the browser's HTTP origin with the HTTP or WebSocket endpoint."""
    host = connection.headers.get("host", "")
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    scheme = {"ws": "http", "wss": "https"}.get(connection.url.scheme, connection.url.scheme)
    return bool(
        host
        and parsed.scheme == scheme
        and parsed.netloc.lower() == host.lower()
        and not (parsed.path or parsed.query or parsed.fragment)
    )


def csrf_guard(request: Request) -> None:
    """Refuse cross-site writes: JSON bodies only, and the browser must say it is same-origin.

    Together with the ``SameSite=Strict`` session cookie this means another site
    can neither submit a form here nor make a browser send a credentialed JSON
    request (that needs a CORS preflight, which is never granted).
    """
    if request.method in SAFE_METHODS:
        return
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "requests that change something must send Content-Type: application/json",
        )
    origin = request.headers.get("origin")
    if origin is not None and not same_origin(origin, request):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "cross-origin request refused")
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site is not None and fetch_site not in SAME_SITE_FETCH:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "cross-site request refused")
