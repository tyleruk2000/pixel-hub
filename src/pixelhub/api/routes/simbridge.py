"""Settings → Sim bridge: bridge tokens and connection status (docs/sim-bridge.md).

Every route needs a session and passes the CSRF guard. A new token's secret is
returned once by ``POST``; afterwards only its name, id and status are shown.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel, ConfigDict, Field

from pixelhub.api.bridge import BASE_PATH
from pixelhub.api.deps import HubDep, csrf_guard, require_session
from pixelhub.integrations.simbridge.protocol import PROTOCOL_VERSION
from pixelhub.integrations.simbridge.service import MAX_TOKENS, SimBridgeService

router = APIRouter(
    prefix="/api/sim-bridge",
    tags=["sim bridge"],
    dependencies=[Depends(require_session), Depends(csrf_guard)],
)


class SimSeenOut(BaseModel):
    sim: str
    running: bool
    version: str | None
    last_message_at: datetime | None


class BridgeOut(BaseModel):
    id: str
    name: str
    created_at: datetime
    connected: bool
    transport: str | None
    address: str | None
    bridge_version: str | None
    last_message_at: datetime | None
    last_message_age_s: float | None
    accepted: int
    dropped: int
    invalid: int
    last_error: str | None
    sims: list[SimSeenOut]


class SimBridgeOut(BaseModel):
    protocol: int
    ingest_path: str
    max_tokens: int
    bridges: list[BridgeOut]


class TokenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=40)]


class TokenOut(BaseModel):
    bridge: BridgeOut
    token: str = Field(description="Shown once: paste it into the bridge")


def _service(hub: HubDep) -> SimBridgeService:
    service: SimBridgeService = hub.sim_bridge
    return service


def _out(service: SimBridgeService) -> SimBridgeOut:
    return SimBridgeOut(
        protocol=PROTOCOL_VERSION,
        ingest_path=f"{BASE_PATH}/stream",
        max_tokens=MAX_TOKENS,
        bridges=[BridgeOut.model_validate(row) for row in service.status()],
    )


@router.get("")
async def get_status(hub: HubDep) -> SimBridgeOut:
    return _out(_service(hub))


@router.post("/tokens", status_code=status.HTTP_201_CREATED)
async def create_token(body: TokenIn, hub: HubDep) -> TokenOut:
    service = _service(hub)
    try:
        token, secret = await service.create_token(body.name)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    row = next(r for r in service.status() if r["id"] == token.id)
    return TokenOut(bridge=BridgeOut.model_validate(row), token=secret)


@router.delete("/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_token(
    token_id: Annotated[str, Path(pattern=r"^b[0-9a-f]{8}$")], hub: HubDep
) -> None:
    try:
        await _service(hub).revoke(token_id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
