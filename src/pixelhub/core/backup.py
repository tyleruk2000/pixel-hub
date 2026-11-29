"""The backup file: every setting except secrets and credentials, as versioned JSON."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from pixelhub.devices.targets import (
    MAX_TARGETS,
    FollowMain,
    MainTarget,
    ShowApp,
    ShowPlaylist,
    StoredTarget,
)
from pixelhub.scheduler.model import AutomationSettings
from pixelhub.sdk.manifest import APP_ID_PATTERN
from pixelhub.settings import (
    DataSettings,
    DisplaySettings,
    GeneralSettings,
    PanelSettings,
)
from pixelhub.store.legacy import automation_from_rotation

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
    version: Literal[1, 2, 3] = 3
    """1: before Phase 5 (``rotation`` and ``selected`` instead of ``automation``);
    2: before display targets."""
    created_at: AwareDatetime
    pixelhub_version: str = Field(max_length=40)
    display: DisplaySettings
    panel: PanelSettings = Field(default_factory=PanelSettings)
    """Absent in backups from before the LED panel driver (Phase 3)."""
    general: GeneralSettings
    data: DataSettings = Field(default_factory=DataSettings)
    """Absent in backups from before data providers (Phase 4)."""
    automation: AutomationSettings = Field(default_factory=AutomationSettings)
    """Playlists, schedules, triggers, night mode, brightness schedule (version 2)."""
    rotation: dict[str, Any] | None = Field(default=None, exclude=True)
    """Version 1 only: converted into ``automation`` on load."""
    selected: dict[str, Any] | None = Field(default=None, exclude=True)
    """Version 1 only."""
    apps: dict[AppId, AppBackup] = Field(max_length=MAX_APPS)
    main_target: MainTarget = Field(default_factory=MainTarget)
    targets: list[StoredTarget] = Field(default_factory=list, max_length=MAX_TARGETS)
    """Displays besides the main one (version 3). Never device tokens: restored devices
    must pair again (choose "replace" to keep their settings)."""

    @model_validator(mode="before")
    @classmethod
    def _upgrade(cls, data: Any) -> Any:  # noqa: ANN401 - raw JSON
        """A version 1 backup's playlist becomes the Default playlist, as on upgrade."""
        if isinstance(data, dict) and data.get("version") == 1 and "automation" not in data:
            converted = automation_from_rotation(data.get("rotation"), data.get("selected"))
            return {**data, "automation": converted}
        return data

    def restorable_automation(self, installed: set[str]) -> AutomationSettings:
        """The automation settings without playlist items for apps not installed here."""
        playlists = tuple(
            p.model_copy(update={"items": tuple(i for i in p.items if i.app in installed)})
            for p in self.automation.playlists
        )
        return self.automation.model_copy(update={"playlists": playlists})

    def restorable_targets(
        self, installed: set[str], automation: AutomationSettings
    ) -> list[StoredTarget]:
        """Targets whose app or playlist is missing here follow the main display instead."""
        playlists = {p.id for p in automation.playlists}
        restored = []
        for target in self.targets:
            assignment = target.assignment
            if (isinstance(assignment, ShowApp) and assignment.app not in installed) or (
                isinstance(assignment, ShowPlaylist) and assignment.playlist not in playlists
            ):
                restored.append(target.model_copy(update={"assignment": FollowMain()}))
            else:
                restored.append(target)
        return restored


class RestoreResult(BaseModel):
    restored_apps: list[str]
    skipped_apps: list[str]
    """In the backup but not installed here; their settings were not restored."""


def backup_filename(at: datetime) -> str:
    return f"pixelhub-backup-{at.strftime('%Y%m%d-%H%M%S')}.json"
