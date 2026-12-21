"""The backup file: every setting except secrets and credentials, as versioned JSON.

Version history: 1 before automation (``rotation``/``selected``), 2 before display
targets, 3 before integrations, 4 adds MQTT, Home Assistant, custom sources, device
discovery, network and HTTPS settings. Sections a backup does not have are left as
they are on restore (and listed), so restoring an old backup never wipes them.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from pixelhub.dashboards.model import MAX_BROWSER_SCREENS, MAX_DASHBOARDS, BrowserScreen, Dashboard
from pixelhub.devices.discovery import DiscoverySettings
from pixelhub.devices.targets import (
    MAX_TARGETS,
    FollowMain,
    MainTarget,
    ShowApp,
    ShowPlaylist,
    StoredTarget,
    WeeklySchedule,
)
from pixelhub.integrations.settings import CustomSources, HomeAssistantSettings, MqttSettings
from pixelhub.net.settings import NetworkSettings, TlsSettings
from pixelhub.scheduler.model import AppTarget, AutomationSettings, Target
from pixelhub.sdk.manifest import APP_ID_PATTERN
from pixelhub.settings import (
    IDLE_APP,
    DataSettings,
    DisplaySettings,
    GeneralSettings,
    PanelSettings,
)
from pixelhub.store.legacy import automation_from_rotation

MAX_APPS = 200
BACKUP_VERSION: Literal[4] = 4

INCLUDED = (
    "Display, LED panel, location, time zone and units",
    "Automation: playlists, schedules, triggers, night mode, brightness",
    "Every app's settings and whether it is enabled",
    "Displays and devices (names, settings, assignments)",
    "Data sources: live or simulated",
    "MQTT, Home Assistant and custom sources, including URLs and plain header values",
    "Device discovery, public address, flasher link and HTTPS settings",
    "Browser screens and published dashboard layouts",
)
EXCLUDED = (
    "Management sessions and first-run status",
    "Stored API credentials, MQTT and broker passwords and the Home Assistant token",
    "Webhook tokens and tokens for push keys. Create new tokens on a new server.",
    "Sim Bridge tokens. Reconnect each bridge on a new server.",
    "Device tokens: restored displays pair again",
    "Dashboard display links: make a new link for each wall screen",
    "HTTPS certificates and private keys",
    "Apps' saved state and cache (running timers, replay positions, offline data)",
)
OPTIONAL_SECTIONS = ("mqtt", "homeassistant", "custom_sources", "discovery", "network", "tls")
"""Version 4 sections; absent ones are left unchanged by a restore."""

AppId = Annotated[str, StringConstraints(pattern=APP_ID_PATTERN, max_length=40)]


class AppBackup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)


class Backup(BaseModel):
    """Restoring validates the whole document (and each app config) before writing anything."""

    model_config = ConfigDict(extra="forbid")

    format: Literal["pixelhub-backup"] = "pixelhub-backup"
    version: Literal[1, 2, 3, 4] = BACKUP_VERSION
    """1: before Phase 5 (``rotation`` and ``selected`` instead of ``automation``);
    2: before display targets; 3: before integrations, network and HTTPS settings."""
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
    mqtt: MqttSettings | None = None
    homeassistant: HomeAssistantSettings | None = None
    custom_sources: CustomSources | None = None
    """Webhook and push token hashes are always empty here."""
    discovery: DiscoverySettings | None = None
    network: NetworkSettings | None = None
    tls: TlsSettings | None = None
    """Version 4. Never certificates or keys."""
    dashboards: list[Dashboard] | None = Field(default=None, max_length=MAX_DASHBOARDS)
    """Browser dashboards, published versions (absent: left as they are). Never display
    link tokens."""

    browser_screens: list[BrowserScreen] | None = Field(
        default=None, max_length=MAX_BROWSER_SCREENS
    )

    @model_validator(mode="after")
    def check_browser_screens(self) -> Backup:
        if self.dashboards is None and self.browser_screens is not None:
            raise ValueError("browser screens require their dashboards")
        dashboards = {d.id: d for d in self.dashboards or []}
        if len(dashboards) != len(self.dashboards or []):
            raise ValueError("duplicate dashboard id")
        ids: set[str] = set()
        for screen in self.browser_screens or []:
            board = dashboards.get(screen.dashboard_id)
            if screen.id in ids or board is None or screen.resolved(board) != screen:
                raise ValueError("invalid browser screen, dashboard or start page")
            ids.add(screen.id)
        return self

    @model_validator(mode="before")
    @classmethod
    def _upgrade(cls, data: Any) -> Any:  # noqa: ANN401 - raw JSON
        """A version 1 backup's playlist becomes the Default playlist, as on upgrade."""
        if isinstance(data, dict) and data.get("version") == 1 and "automation" not in data:
            converted = automation_from_rotation(data.get("rotation"), data.get("selected"))
            return {**data, "automation": converted}
        return data

    def present(self) -> dict[str, BaseModel]:
        """The version 4 sections this backup holds."""
        sections = {name: getattr(self, name) for name in OPTIONAL_SECTIONS}
        return {name: value for name, value in sections.items() if value is not None}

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
        """Keep weekly schedules independent, even if an optional plugin is absent."""
        playlists = {p.id for p in automation.playlists}

        def known(value: Target) -> bool:
            return (
                value.app in installed
                if isinstance(value, AppTarget)
                else value.playlist in playlists
            )

        restored = []
        for target in self.targets:
            assignment = target.assignment
            if (isinstance(assignment, ShowApp) and assignment.app not in installed) or (
                isinstance(assignment, ShowPlaylist) and assignment.playlist not in playlists
            ):
                restored.append(target.model_copy(update={"assignment": FollowMain()}))
            elif isinstance(assignment, WeeklySchedule):
                weekly = WeeklySchedule(
                    default=assignment.default
                    if known(assignment.default)
                    else AppTarget(app=IDLE_APP),
                    rules=tuple(rule for rule in assignment.rules if known(rule.target)),
                )
                restored.append(target.model_copy(update={"assignment": weekly}))
            else:
                restored.append(target)
        return restored


class RestoreResult(BaseModel):
    restored_apps: list[str]
    skipped_apps: list[str]
    """In the backup but not installed here; their settings were not restored."""
    restored_sections: list[str] = []
    """Version 4 sections that were restored (``mqtt``, ``network``...)."""
    unchanged_sections: list[str] = []
    """Sections the backup does not have (an older version): left as they were."""
    notes: list[str] = []
    """What to do next: credentials to set again, webhooks needing a token..."""


class BackupContents(BaseModel):
    """What a backup holds and leaves out, shown before downloading."""

    version: int = BACKUP_VERSION
    included: list[str] = list(INCLUDED)
    excluded: list[str] = list(EXCLUDED)


def backup_filename(at: datetime) -> str:
    return f"pixelhub-backup-{at.strftime('%Y%m%d-%H%M%S')}.json"
