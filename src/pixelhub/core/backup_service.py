"""Validate backup data, persist the replacement and apply it to the running hub.

The versioned file format lives in core.backup. Finish validation before writing
and hold the device configuration lock until runtime targets match the database.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import BaseModel, ValidationError

from pixelhub import __version__
from pixelhub.core.backup import OPTIONAL_SECTIONS, AppBackup, Backup, RestoreResult
from pixelhub.core.configuration import config_errors, preferences_from, stored_config
from pixelhub.core.errors import ConfigInvalidError, SettingsError
from pixelhub.devices.discovery import DiscoverySettings
from pixelhub.integrations.settings import CustomSources, HomeAssistantSettings, MqttSettings
from pixelhub.net.settings import NetworkSettings, TlsSettings
from pixelhub.scheduler.model import StoredPin, reference_errors
from pixelhub.settings import IDLE_APP
from pixelhub.store import AppRecord, TargetRecord

if TYPE_CHECKING:
    from pixelhub.core.hub import Hub
    from pixelhub.registry import InstalledApp

M = TypeVar("M", bound=BaseModel)


def snapshot(hub: Hub) -> Backup:
    mqtt, homeassistant, custom = hub.integrations.for_backup()
    return Backup(
        created_at=hub.clock.now(),
        pixelhub_version=__version__,
        display=hub.display_settings,
        panel=hub.panel.settings,
        general=hub.general,
        data=hub.data,
        automation=hub.automation,
        main_target=hub.main_target,
        targets=[runtime.target for runtime in hub.targets.all()],
        mqtt=mqtt,
        homeassistant=homeassistant,
        custom_sources=custom,
        discovery=hub.discovery_settings,
        network=hub.network.settings,
        tls=hub.https.settings,
        dashboards=hub.dashboards.for_backup(),
        browser_screens=hub.dashboards.screens(),
        apps={
            app_id: AppBackup(
                enabled=hub.is_enabled(app_id), config=stored_config(app.plugin.config)
            )
            for app_id, app in hub.registry.apps.items()
        },
    )


async def restore(hub: Hub, backup: Backup) -> RestoreResult:
    """Validate everything first; then write in one transaction and apply."""
    updated, records = _restorable_apps(hub, backup)
    width, height = backup.display.logical_size
    if not hub.can_render(IDLE_APP, width, height):
        raise SettingsError(f"the backup's display size {width}x{height} is too small")
    panel = backup.panel
    if panel.enabled and (backup.display.width, backup.display.height) != panel.size:
        raise SettingsError(
            f"the backup's display size does not match its LED panel layout {panel.describe()}"
        )
    automation = backup.restorable_automation(set(hub.registry.apps))
    reference = reference_errors(
        automation,
        set(hub.registry.apps),
        has_location=preferences_from(backup.general).location is not None,
        prefix=["automation"],
    )
    if reference:
        raise ConfigInvalidError(reference)
    targets = backup.restorable_targets(set(hub.registry.apps), automation)
    for index, target in enumerate(targets):
        configs = {
            app_id: hub.configured_app(
                app_id, raw, prefix=("body", "targets", index, "app_configs", app_id)
            ).plugin.config.model_dump(mode="json")
            for app_id, raw in target.app_configs.items()
            if app_id in hub.registry.apps
        }
        targets[index] = target.model_copy(update={"app_configs": configs})
    sections, notes = _restorable_sections(hub, backup)
    settings: dict[str, BaseModel] = {
        "display": backup.display,
        "panel": panel,
        "general": backup.general,
        "data": backup.data,
        "automation": automation,
        "pin": StoredPin(),
        "main_target": backup.main_target,
        **sections,
    }
    async with hub.devices.configuration_lock:
        await asyncio.to_thread(
            hub.store.replace_configuration,
            {key: value.model_dump(mode="json") for key, value in settings.items()},
            records,
            [TargetRecord(t.id, t.model_dump(mode="json")) for t in targets],
        )
        await hub.apply_restored_settings(backup, automation, updated, records, targets)
    await hub.refresh_event_sources()
    await _apply_restored_sections(hub, sections)
    if backup.dashboards is not None:
        notes = notes + await hub.dashboards.restore(backup.dashboards, backup.browser_screens)
    skipped = sorted(set(backup.apps) - set(records))
    hub.events.emit("settings.changed", "Settings restored from backup")
    return RestoreResult(
        restored_apps=sorted(records),
        skipped_apps=skipped,
        restored_sections=sorted(sections),
        unchanged_sections=sorted(set(OPTIONAL_SECTIONS) - set(sections)),
        notes=notes,
    )


def _restorable_apps(
    hub: Hub, backup: Backup
) -> tuple[dict[str, InstalledApp], dict[str, AppRecord]]:
    """Each installed app's restored instance and record; every config error at once."""
    errors: list[dict[str, Any]] = []
    updated: dict[str, InstalledApp] = {}
    records: dict[str, AppRecord] = {}
    for app_id, entry in backup.apps.items():
        if app_id not in hub.registry.apps:
            continue
        app = hub.registry.apps[app_id]
        try:
            config = app.validate_config(entry.config)
            updated[app_id] = app.with_config(config)
        except ValidationError as exc:
            errors.extend(config_errors(exc, ("body", "apps", app_id, "config")))
            continue
        except Exception as exc:  # noqa: BLE001 - plugin code; reported as a field error
            errors.append(
                {"loc": ["body", "apps", app_id, "config"], "msg": str(exc), "type": "plugin"}
            )
            continue
        records[app_id] = AppRecord(entry.enabled, stored_config(config))
    if errors:
        raise ConfigInvalidError(errors)
    return updated, records


def _restorable_sections(hub: Hub, backup: Backup) -> tuple[dict[str, BaseModel], list[str]]:
    """The version 4 sections to write, and what the owner must do afterwards."""
    sections = backup.present()
    notes: list[str] = []
    if backup.custom_sources is not None:
        custom, hook_notes = hub.integrations.restorable(backup.custom_sources)
        sections["custom_sources"] = custom
        notes += hook_notes
    notes += hub.integrations.missing_credentials(
        backup.mqtt, backup.homeassistant, backup.custom_sources
    )
    if backup.tls is not None and backup.tls.enabled and backup.tls.mode == "imported":
        notes.append("HTTPS uses an imported certificate: upload it again here")
    return sections, notes


async def _apply_restored_sections(hub: Hub, sections: dict[str, BaseModel]) -> None:
    """Apply the version 4 sections a restore has written."""

    def get(name: str, model: type[M]) -> M | None:
        value = sections.get(name)
        return value if isinstance(value, model) else None

    await hub.integrations.apply_restored(
        get("mqtt", MqttSettings),
        get("homeassistant", HomeAssistantSettings),
        get("custom_sources", CustomSources),
    )
    if (discovery := get("discovery", DiscoverySettings)) is not None:
        hub.discovery_settings = discovery
        await hub.discovery.apply(discovery)
    if (network := get("network", NetworkSettings)) is not None:
        hub.network.settings = network
        await hub.discovery.readvertise(hub.network.address().url)
    if (tls_settings := get("tls", TlsSettings)) is not None:
        hub.https.settings = tls_settings
        await hub.https.apply()
