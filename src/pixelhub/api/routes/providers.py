"""Data provider status (for the Applications page, the Overview and health)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from pixelhub.api.deps import HubDep, csrf_guard, require_session
from pixelhub.api.schemas import ProviderOut, ProvidersOut

router = APIRouter(
    prefix="/api/providers",
    tags=["providers"],
    dependencies=[Depends(require_session), Depends(csrf_guard)],
)


@router.get("")
def list_providers(hub: HubDep) -> ProvidersOut:
    """Every provider an installed app declares, with each cached key's status."""
    statuses = hub.providers.statuses()
    out: list[ProviderOut] = []
    for provider_id in hub.provider_ids():
        apps = [
            app_id
            for app_id, app in hub.registry.apps.items()
            if provider_id in app.manifest.required_providers
        ]
        out.append(
            ProviderOut(
                id=provider_id,
                mode=hub.data.providers.get(provider_id, "default"),
                simulated=hub.providers.is_simulated(provider_id),
                apps=apps,
                entries=[s for s in statuses if s.provider_id == provider_id],
            )
        )
    return ProvidersOut(simulate=hub.data.simulate, providers=out)
