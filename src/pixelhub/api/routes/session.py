"""Passwordless management on trusted networks. Display pages never open a session."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status

from pixelhub.api.deps import (
    SESSION_COOKIE,
    HubDep,
    csrf_guard,
    is_authenticated,
    require_session,
    session_token,
)
from pixelhub.api.schemas import EmptySessionIn, SessionOut
from pixelhub.auth.sessions import SESSION_TTL

router = APIRouter(prefix="/api", tags=["session"], dependencies=[Depends(csrf_guard)])


@router.get("/session")
def session(request: Request, hub: HubDep) -> SessionOut:
    """Read the current session and onboarding state without issuing a cookie."""
    return SessionOut(
        setup_required=hub.auth.setup_required, authenticated=is_authenticated(request, hub)
    )


@router.post("/session")
async def open_session(
    body: EmptySessionIn, request: Request, response: Response, hub: HubDep
) -> SessionOut:
    """Any client that can reach this server can request management access."""
    del body
    if not is_authenticated(request, hub):
        token, expires = await hub.auth.sessions.create()
        response.set_cookie(
            SESSION_COOKIE,
            token,
            expires=expires,
            max_age=int(SESSION_TTL.total_seconds()),
            path="/",
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
        )
    return SessionOut(setup_required=hub.auth.setup_required, authenticated=True)


@router.post("/setup", dependencies=[Depends(require_session)])
async def setup(body: EmptySessionIn, hub: HubDep) -> SessionOut:
    """Finish or skip the optional location and time preferences."""
    del body
    if await hub.auth.complete_setup():
        hub.events.emit("auth", "First-run setup completed")
    return SessionOut(setup_required=False, authenticated=True)


@router.delete("/session", status_code=status.HTTP_204_NO_CONTENT)
async def end_session(request: Request, response: Response, hub: HubDep) -> None:
    token = session_token(request)
    if token:
        await hub.auth.sessions.revoke(token)
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="strict")
