"""Location, time zone, units, API credentials, backup and restore."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status

from pixelhub.api.deps import HubDep, csrf_guard, require_session
from pixelhub.api.schemas import SECRET_NAME_PATTERN, SecretIn, SecretOut
from pixelhub.core.backup import Backup, BackupContents, RestoreResult, backup_filename
from pixelhub.settings import DataSettings, GeneralSettings

router = APIRouter(
    prefix="/api/settings",
    tags=["settings"],
    dependencies=[Depends(require_session), Depends(csrf_guard)],
)

SecretName = Annotated[str, Path(pattern=SECRET_NAME_PATTERN, max_length=64)]


@router.get("/general")
def get_general(hub: HubDep) -> GeneralSettings:
    return hub.general


@router.put("/general")
async def put_general(body: GeneralSettings, hub: HubDep) -> GeneralSettings:
    """Applied live: apps that follow the system time zone or units re-render."""
    await hub.set_general(body)
    return hub.general


@router.get("/data")
def get_data(hub: HubDep) -> DataSettings:
    return hub.data


@router.put("/data")
async def put_data(body: DataSettings, hub: HubDep) -> DataSettings:
    """Live or simulated data, globally and per provider. Switching drops cached data."""
    await hub.set_data(body)
    return hub.data


@router.get("/secrets")
def list_secrets(hub: HubDep) -> list[SecretOut]:
    """Names of stored credentials. Values are write-only and never returned."""
    return [SecretOut(name=s.name, updated_at=s.updated_at) for s in hub.store.secrets()]


@router.put("/secrets/{name}", status_code=status.HTTP_204_NO_CONTENT)
async def put_secret(name: SecretName, body: SecretIn, hub: HubDep) -> None:
    await hub.set_secret(name, body.value)


@router.delete("/secrets/{name}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_secret(name: SecretName, hub: HubDep) -> None:
    if not await hub.delete_secret(name):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no credential named {name!r}")


@router.get("/backup/contents")
def backup_contents() -> BackupContents:
    """What a backup includes and leaves out (shown before downloading)."""
    return BackupContents()


@router.get("/backup", response_model=Backup)
def backup(hub: HubDep) -> Response:
    """Every setting except credentials and the password, as a JSON download."""
    document = hub.backup()
    return Response(
        document.model_dump_json(indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{backup_filename(document.created_at)}"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/restore")
async def restore(body: Backup, hub: HubDep) -> RestoreResult:
    """Validates the whole backup (every app config too) before changing anything.
    Sections an older backup lacks are left as they are and listed."""
    return await hub.restore(body)
