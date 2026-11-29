"""The backup file: every setting except secrets and credentials, as versioned JSON."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from pixelhub.sdk.manifest import APP_ID_PATTERN
from pixelhub.settings import (
    DataSettings,
    DisplaySettings,
    GeneralSettings,
    PanelSettings,
    RotationSettings,
    SelectedApp,
)

MAX_APPS = 200

AppId = Annotated[str, StringConstraints(pattern=APP_ID_PATTERN, max_length=40)]


class AppBackup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)


class Backup(BaseModel):
    """Restoring validates the whole document (and each app config) before writing anything."""

    model_config = ConfigDict(extra="forbid")

    format: Literal["pixelhub-backup"] = "pixelhub-backup"
    version: Literal[1] = 1
    created_at: AwareDatetime
    pixelhub_version: str = Field(max_length=40)
    display: DisplaySettings
    panel: PanelSettings = Field(default_factory=PanelSettings)
    """Absent in backups from before the LED panel driver (Phase 3)."""
    general: GeneralSettings
    data: DataSettings = Field(default_factory=DataSettings)
    """Absent in backups from before data providers (Phase 4)."""
    rotation: RotationSettings
    selected: SelectedApp
    apps: dict[AppId, AppBackup] = Field(max_length=MAX_APPS)


class RestoreResult(BaseModel):
    restored_apps: list[str]
    skipped_apps: list[str]
    """In the backup but not installed here; their settings were not restored."""


def backup_filename(at: datetime) -> str:
    return f"pixelhub-backup-{at.strftime('%Y%m%d-%H%M%S')}.json"
