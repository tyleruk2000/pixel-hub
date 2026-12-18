"""Network and security settings: the public address, the flasher link, and HTTPS."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from pixelhub.api.deps import HubDep, csrf_guard, require_session
from pixelhub.core.https import HttpsStatus
from pixelhub.net import tls
from pixelhub.net.address import Source
from pixelhub.net.settings import NetworkSettings, TlsSettings

router = APIRouter(
    prefix="/api/settings",
    tags=["settings"],
    dependencies=[Depends(require_session), Depends(csrf_guard)],
)

PEM_LIMIT = tls.MAX_PEM


class AddressOut(BaseModel):
    url: str | None
    """None inside a container without a public address set: use this device's address."""
    source: Source
    container: bool


class NetworkOut(BaseModel):
    local_flasher: bool
    settings: NetworkSettings
    address: AddressOut
    restart: Literal["systemd", "container"] | None
    """What restarts PixelHub after ``POST /api/system/restart``; None: restart it yourself."""


class ImportIn(BaseModel):
    certificate: str = Field(min_length=1, max_length=PEM_LIMIT)
    """PEM: the server certificate first, then intermediates."""
    private_key: str = Field(min_length=1, max_length=PEM_LIMIT)
    """PEM, unencrypted. Stored with mode 0600 and never returned."""


class ImportOut(BaseModel):
    status: HttpsStatus
    warnings: list[str]


class RegenerateIn(BaseModel):
    new_ca: bool = False
    """Also a new certificate authority: every device must trust it again."""


def network_out(request: Request, hub: HubDep) -> NetworkOut:
    address = hub.network.address()
    return NetworkOut(
        local_flasher=request.app.state.local_flasher,
        settings=hub.network.settings,
        address=AddressOut(url=address.url, source=address.source, container=address.container),
        restart=getattr(request.app.state, "restart_supervisor", None),
    )


@router.get("/network")
def get_network(request: Request, hub: HubDep) -> NetworkOut:
    return network_out(request, hub)


@router.put("/network")
async def put_network(body: NetworkSettings, request: Request, hub: HubDep) -> NetworkOut:
    """Applied live: the setup screen, help texts and mDNS use the new address."""
    await hub.set_network(body)
    return network_out(request, hub)


@router.get("/https")
def get_https(hub: HubDep) -> HttpsStatus:
    return hub.https.status()


@router.put("/https")
async def put_https(body: TlsSettings, hub: HubDep) -> HttpsStatus:
    """Turning HTTPS on starts its listener (a certificate is generated if needed);
    changing the port moves it; off stops it. HTTP always stays on."""
    await hub.set_https(body)
    return hub.https.status()


@router.post("/https/import")
async def import_certificate(body: ImportIn, hub: HubDep) -> ImportOut:
    """Validate (parses, key matches, in date) and store; warnings for names it lacks."""
    try:
        warnings = await hub.https.import_certificate(body.certificate, body.private_key)
    except tls.CertificateError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except tls.TlsUnavailableError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    hub.events.emit("settings.changed", "HTTPS certificate imported")
    return ImportOut(status=hub.https.status(), warnings=warnings)


@router.delete("/https/import", status_code=status.HTTP_204_NO_CONTENT)
async def delete_import(hub: HubDep) -> None:
    if not await hub.https.delete_import():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no imported certificate")


@router.post("/https/regenerate")
async def regenerate(body: RegenerateIn, hub: HubDep) -> HttpsStatus:
    try:
        await hub.https.regenerate(new_ca=body.new_ca)
    except tls.TlsUnavailableError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    what = "certificate authority and certificate" if body.new_ca else "certificate"
    hub.events.emit("settings.changed", f"HTTPS {what} generated")
    return hub.https.status()


@router.get("/https/ca.crt")
def ca_certificate(hub: HubDep) -> Response:
    """The local CA certificate (PEM) to install as trusted; never a key."""
    pem = hub.https.ca_pem()
    if pem is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no local certificate authority yet")
    return Response(
        pem,
        media_type="application/x-x509-ca-cert",
        headers={
            "Content-Disposition": 'attachment; filename="pixelhub-local-ca.crt"',
            "Cache-Control": "no-store",
        },
    )
