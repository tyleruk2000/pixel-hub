"""First-run setup, login, logout and password change."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from pixelhub.api.deps import (
    SESSION_COOKIE,
    HubDep,
    SessionDep,
    client_id,
    csrf_guard,
    is_authenticated,
    session_token,
)
from pixelhub.api.schemas import LoginIn, PasswordChangeIn, SessionOut, SetupIn
from pixelhub.auth import InvalidCredentialsError, RateLimitedError, SetupNotPendingError

router = APIRouter(prefix="/api", tags=["session"], dependencies=[Depends(csrf_guard)])


def _set_cookie(request: Request, response: Response, token: str, expires: datetime) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        expires=expires,
        path="/",
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )


def _refuse(exc: Exception) -> HTTPException:
    if isinstance(exc, RateLimitedError):
        return HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            str(exc),
            headers={"Retry-After": str(max(1, round(exc.retry_after)))},
        )
    if isinstance(exc, SetupNotPendingError):
        return HTTPException(status.HTTP_409_CONFLICT, str(exc))
    return HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc))


@router.get("/session")
def session(request: Request, hub: HubDep) -> SessionOut:
    """Whether first-run setup is pending and whether the caller is logged in."""
    return SessionOut(
        setup_required=hub.auth.setup_required, authenticated=is_authenticated(request, hub)
    )


@router.post("/setup")
async def setup(body: SetupIn, request: Request, response: Response, hub: HubDep) -> SessionOut:
    """Create the admin password with the code shown on the display; logs the caller in."""
    try:
        token, expires = await hub.complete_setup(client_id(request), body.code, body.password)
    except (RateLimitedError, InvalidCredentialsError, SetupNotPendingError) as exc:
        raise _refuse(exc) from exc
    _set_cookie(request, response, token, expires)
    return SessionOut(setup_required=False, authenticated=True)


@router.post("/session")
async def login(body: LoginIn, request: Request, response: Response, hub: HubDep) -> SessionOut:
    if hub.auth.setup_required:
        raise HTTPException(status.HTTP_409_CONFLICT, "setup required")
    try:
        token, expires = await hub.auth.login(client_id(request), body.password)
    except (RateLimitedError, InvalidCredentialsError) as exc:
        raise _refuse(exc) from exc
    _set_cookie(request, response, token, expires)
    hub.events.emit("auth", f"Logged in from {client_id(request)}")
    return SessionOut(setup_required=False, authenticated=True)


@router.delete("/session", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response, hub: HubDep) -> None:
    token = session_token(request)
    if token:
        await hub.auth.sessions.revoke(token)
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="strict")


@router.post("/session/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: PasswordChangeIn, request: Request, token: SessionDep, hub: HubDep
) -> None:
    """Sets a new password and ends every other session."""
    try:
        await hub.auth.change_password(client_id(request), body.current, body.new, keep=token)
    except InvalidCredentialsError as exc:
        # 403, not 401: the session is fine, the confirmation is wrong.
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except RateLimitedError as exc:
        raise _refuse(exc) from exc
    hub.events.emit("auth", "Admin password changed")
