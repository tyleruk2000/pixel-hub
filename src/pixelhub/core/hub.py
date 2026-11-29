"""The hub: one object that owns the store, registry, engine, scheduler and auth,
and applies every management change live (no restarts).

The API layer only translates HTTP to calls on this class. Settings are read
from the store once at start and cached here; each change is validated,
written (only if it differs), then applied to the running system.
"""

from __future__ import annotations

import asyncio
import logging
import zoneinfo
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import BaseModel, ValidationError

from pixelhub import __version__
from pixelhub.apps.setup import SetupScreenApp, SetupScreenConfig
from pixelhub.auth import AuthService
from pixelhub.core.applogs import AppLogs
from pixelhub.core.backup import AppBackup, Backup, RestoreResult
from pixelhub.core.clients import DisplayClients
from pixelhub.core.events import EventLog
from pixelhub.core.panel import PanelService
from pixelhub.core.system import SystemMonitor, primary_address
from pixelhub.core.watch import Watched
from pixelhub.engine import AppServices, Engine, UnsupportedGeometryError
from pixelhub.engine.tasks import cancel_and_wait, spawn
from pixelhub.providers import ProviderManager, ProviderState, ProviderStatus
from pixelhub.registry import AppRegistry, InstalledApp, build_registry
from pixelhub.scheduler import Override, Plan, Scheduler, Step
from pixelhub.sdk import Location, Preferences
from pixelhub.settings import (
    IDLE_APP,
    DataSettings,
    DisplaySettings,
    GeneralSettings,
    PanelSettings,
    RotationSettings,
    SelectedApp,
)
from pixelhub.store import AppRecord, Store

if TYPE_CHECKING:
    from collections.abc import Iterable
    from datetime import datetime
    from pathlib import Path

    from pixelhub.clock import Clock
    from pixelhub.config import BootConfig
    from pixelhub.sdk import AppPlugin

log = logging.getLogger(__name__)

SETUP_APP = "setup"
TEST_PATTERN_APP = "testpattern"
SETUP_CODE_FILE = "setup-code"
WILDCARD_HOSTS = frozenset({"", "0.0.0.0", "::", "[::]"})  # noqa: S104 - compared, not bound

M = TypeVar("M", bound=BaseModel)


class SettingsError(ValueError):
    """A change that validates on its own but cannot be applied (message is user-facing)."""


class ConfigInvalidError(ValueError):
    """Field-level validation errors, with ``loc`` relative to the request body."""

    def __init__(self, errors: list[dict[str, Any]]) -> None:
        super().__init__("invalid configuration")
        self.errors = errors


@dataclass(frozen=True, slots=True)
class DisplayState:
    """What the main display shows; display clients follow every change."""

    app: str
    width: int
    """Logical (upright) size."""
    height: int
    brightness: int


def preferences_from(general: GeneralSettings) -> Preferences:
    loc = general.location
    location = (
        Location(loc.name, loc.latitude, loc.longitude)
        if loc.latitude is not None and loc.longitude is not None
        else None
    )
    return Preferences(
        timezone=zoneinfo.ZoneInfo(general.timezone) if general.timezone else None,
        hour_format=general.hour_format,
        units=general.units,
        location=location,
    )


def load_setting(stored: dict[str, Any], key: str, model: type[M]) -> M:
    raw = stored.get(key)
    if raw is None:
        return model()
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        log.warning("stored %s settings are invalid, using defaults: %s", key, exc)
        return model()


def _config_errors(exc: ValidationError, prefix: tuple[str | int, ...]) -> list[dict[str, Any]]:
    return [
        {"loc": [*prefix, *error["loc"]], "msg": error["msg"], "type": error["type"]}
        for error in exc.errors()
    ]


def _stored_config(config: BaseModel) -> dict[str, Any]:
    """Only values that differ from the defaults are stored, so new defaults apply later."""
    return config.model_dump(mode="json", exclude_defaults=True)


def setup_address(host: str, port: int) -> str:
    if host in WILDCARD_HOSTS:
        host = primary_address() or "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"{host}:{port}"


def open_hub(boot: BootConfig, *, builtins: Iterable[type[AppPlugin[Any]]], clock: Clock) -> Hub:
    """Open the store, load plugins with their stored configs and build the hub."""
    store = Store.open(boot.data_dir)
    try:
        auth = AuthService(store, clock.now)
        system: list[AppPlugin[Any]] = []
        if auth.setup_code is not None:
            address = setup_address(boot.host, boot.port)
            system.append(SetupScreenApp(SetupScreenConfig(address=address, code=auth.setup_code)))
            _write_setup_code(boot.data_dir / SETUP_CODE_FILE, auth.setup_code)
            log.warning(
                "first-run setup: open http://%s/ and enter setup code %s "
                "(also shown on the display and in %s)",
                address,
                auth.setup_code,
                boot.data_dir / SETUP_CODE_FILE,
            )
        configs = {app_id: record.config for app_id, record in store.apps().items()}
        registry = build_registry(
            builtins, plugin_dir=boot.plugin_dir, configs=configs, system=system
        )
        return Hub(boot=boot, store=store, registry=registry, auth=auth, clock=clock)
    except BaseException:
        store.close()
        raise


def _write_setup_code(path: Path, code: str) -> None:
    """For headless installs: ``cat`` the code instead of reading the panel. Mode 0600."""
    path.unlink(missing_ok=True)
    with path.open("x", encoding="utf-8") as fh:
        path.chmod(0o600)
        fh.write(f"{code}\n")


class Hub:
    def __init__(
        self,
        *,
        boot: BootConfig,
        store: Store,
        registry: AppRegistry,
        auth: AuthService,
        clock: Clock,
        providers: ProviderManager | None = None,
    ) -> None:
        self.boot = boot
        self.store = store
        self.registry = registry
        self.auth = auth
        self.clock = clock
        stored = store.settings()
        self.display_settings = load_setting(stored, "display", DisplaySettings)
        self.general = load_setting(stored, "general", GeneralSettings)
        self.rotation = load_setting(stored, "rotation", RotationSettings)
        self.selected = load_setting(stored, "selected", SelectedApp)
        self.data = load_setting(stored, "data", DataSettings)
        self.providers = providers or ProviderManager(clock=clock)
        self.providers.set_simulation(self.data.simulate, self.data.overrides())
        records = store.apps()
        self._enabled = {
            app_id: records[app_id].enabled if app_id in records else True
            for app_id in registry.apps
        }
        self.events = EventLog(clock.now)
        self.app_logs = AppLogs(lambda: {a.manifest.id: a.module for a in registry.apps.values()})
        self.clients = DisplayClients()
        self.system = SystemMonitor(boot.data_dir)
        self.engine = Engine(
            registry,
            clock=clock,
            brightness=self.display_settings.brightness,
            preferences=preferences_from(self.general),
            on_error=self._app_error,
            services=AppServices(self.providers, self._secret),
        )
        self.scheduler = Scheduler(
            self._plan(), clock=clock, idle_app=IDLE_APP, on_switch=self._switched
        )
        self.display = Watched(self._display_state())
        self.panel = PanelService(
            load_setting(stored, "panel", PanelSettings),
            self.display_settings,
            engine=self.engine,
            display=self.display,
            events=self.events,
        )
        self._scheduler_task: asyncio.Task[None] | None = None

    # -- lifecycle -----------------------------------------------------------------------

    async def start(self) -> None:
        logging.getLogger().addHandler(self.app_logs)
        self.providers.start()
        self._scheduler_task = spawn(self.scheduler.run(), name="pixelhub-scheduler")
        self.panel.start()

    async def stop(self) -> None:
        if self._scheduler_task is not None:
            await cancel_and_wait(self._scheduler_task)
        await self.panel.stop()
        await self.engine.shutdown()
        await self.providers.aclose()
        logging.getLogger().removeHandler(self.app_logs)
        self.store.close()

    # -- derived state -------------------------------------------------------------------

    def is_enabled(self, app_id: str) -> bool:
        return self._enabled.get(app_id, False)

    def can_render(self, app_id: str, width: int, height: int) -> bool:
        try:
            self.engine.check(app_id, width, height)
        except UnsupportedGeometryError:
            return False
        return True

    def _plan(self) -> Plan:
        width, height = self.display_settings.logical_size
        available = tuple(
            app_id
            for app_id in self.registry.apps
            if self.is_enabled(app_id) and self.can_render(app_id, width, height)
        )
        dwell = self.rotation.default_dwell_s
        playlist = tuple(Step(i.app, i.duration_s or dwell) for i in self.rotation.items)
        return Plan(available, self.selected.app, self.rotation.enabled, playlist)

    def _display_state(self) -> DisplayState:
        width, height = self.display_settings.logical_size
        app = SETUP_APP if self.auth.setup_required else self.scheduler.active
        return DisplayState(app, width, height, self.display_settings.brightness)

    def _replan(self) -> None:
        self.scheduler.set_plan(self._plan())
        self.display.set(self._display_state())

    def _switched(self, app_id: str, reason: str) -> None:
        name = self.registry.resolve(app_id).manifest.name
        self.events.emit("app.switched", f"Showing {name} ({reason})", app=app_id)
        self.display.set(self._display_state())

    def _app_error(self, app_id: str, message: str) -> None:
        self.events.emit("app.error", message, level="error", app=app_id)

    def app(self, app_id: str) -> InstalledApp:
        return self.registry.get(app_id)

    # -- data providers ------------------------------------------------------------------

    def _secret(self, name: str) -> str | None:
        """For apps, through ``AppContext.secret``; values never leave the process."""
        return self.store.secret(name)

    def provider_ids(self) -> list[str]:
        """Every provider id an installed app declares, in catalogue order."""
        ids: dict[str, None] = {}
        for app in self.registry.apps.values():
            ids.update(dict.fromkeys(app.manifest.required_providers))
        return list(ids)

    def app_provider_statuses(self, app_id: str) -> list[ProviderStatus]:
        """Status of each provider key the app used in its current or last run."""
        statuses = (self.providers.status(key) for key in self.engine.provider_keys(app_id))
        return [status for status in statuses if status is not None]

    def provider_problems(self) -> list[str]:
        """One line per subscribed provider whose last attempt failed (for health)."""
        return [
            f"{s.key}: {s.last_error}"
            for s in self.providers.statuses()
            if s.state is ProviderState.ERROR and s.last_error
        ]

    async def set_data(self, settings: DataSettings) -> None:
        await self._put("data", settings)
        changed = settings != self.data
        self.data = settings
        if self.providers.set_simulation(settings.simulate, settings.overrides()):
            self.engine.request_render_all()  # cached data was dropped: show "waiting"
        if changed:
            mode = "simulated" if settings.simulate else "live"
            extra = f", {len(settings.providers)} override(s)" if settings.providers else ""
            self.events.emit("settings.changed", f"Data sources: {mode}{extra}")

    # -- first-run setup -----------------------------------------------------------------

    async def complete_setup(self, client: str, code: str, password: str) -> tuple[str, datetime]:
        session = await self.auth.complete_setup(client, code, password)
        (self.boot.data_dir / SETUP_CODE_FILE).unlink(missing_ok=True)
        self.events.emit("auth", "First-run setup completed")
        self.display.set(self._display_state())
        return session

    # -- settings ------------------------------------------------------------------------

    async def _put(self, key: str, value: BaseModel) -> None:
        await asyncio.to_thread(self.store.put_setting, key, value.model_dump(mode="json"))

    def _check_display(self, settings: DisplaySettings, panel: PanelSettings) -> None:
        width, height = settings.logical_size
        if not self.can_render(IDLE_APP, width, height):
            minimum = self.registry.get(IDLE_APP).manifest
            raise SettingsError(
                f"the display must be at least {minimum.min_width}x{minimum.min_height} "
                f"(upright) so the idle clock fits; {width}x{height} is too small"
            )
        if panel.enabled and (settings.width, settings.height) != panel.size:
            raise SettingsError(
                f"the LED panel output is on and its layout is {panel.describe()}; change the "
                "size in the LED panel settings, or turn the output off first"
            )

    async def set_display(self, settings: DisplaySettings) -> None:
        self._check_display(settings, self.panel.settings)
        await self._put("display", settings)
        old, self.display_settings = self.display_settings, settings
        self.engine.set_brightness(settings.brightness)
        self.panel.update(self.panel.settings, settings)
        self._replan()
        if old != settings:
            self.events.emit(
                "settings.changed",
                f"Display {settings.width}x{settings.height}, {settings.rotation}°, "
                f"{settings.brightness}% brightness",
            )

    async def set_panel(self, settings: PanelSettings) -> None:
        """Save the LED panel settings; while its output is on, the display size follows them."""
        display = self.display_settings
        if settings.enabled:
            width, height = settings.size
            display = display.model_copy(update={"width": width, "height": height})
        self._check_display(display, settings)
        await asyncio.to_thread(
            self.store.replace_configuration,
            {"panel": settings.model_dump(mode="json"), "display": display.model_dump(mode="json")},
            {},
        )
        old = self.panel.settings
        resized, self.display_settings = display != self.display_settings, display
        self.panel.update(settings, display)
        if resized:
            self._replan()
        if old != settings:
            restart = " (restart required)" if self.panel.restart_reasons() else ""
            self.events.emit("settings.changed", f"LED panel settings saved{restart}")

    async def set_general(self, settings: GeneralSettings) -> None:
        await self._put("general", settings)
        changed = settings != self.general
        moved = settings.location != self.general.location
        self.general = settings
        self.engine.set_preferences(preferences_from(settings))
        if moved:  # apps subscribe for a place in start(): let them subscribe again
            await self.engine.restart_running()
        if changed:
            self.events.emit("settings.changed", "Location, time zone and units updated")

    async def set_rotation(self, settings: RotationSettings) -> None:
        unknown = sorted({i.app for i in settings.items} - set(self.registry.apps))
        if unknown:
            raise SettingsError(f"not installed: {', '.join(unknown)}")
        await self._put("rotation", settings)
        changed = settings != self.rotation
        self.rotation = settings
        self._replan()
        if changed:
            state = "on" if settings.enabled else "off"
            self.events.emit("settings.changed", f"Rotation {state}, {len(settings.items)} item(s)")

    async def select_app(self, app_id: str) -> None:
        """Show ``app_id`` now and keep it: rotation stops and any override ends."""
        app = self.registry.get(app_id)
        width, height = self.display_settings.logical_size
        if not self.is_enabled(app_id):
            raise SettingsError(f"{app.manifest.name} is disabled; enable it first")
        if not self.can_render(app_id, width, height):
            raise SettingsError(f"{app.manifest.name} cannot render at {width}x{height}")
        selected = SelectedApp(app=app_id)
        rotation = self.rotation.model_copy(update={"enabled": False})
        await asyncio.to_thread(
            self.store.replace_configuration,
            {"selected": selected.model_dump(), "rotation": rotation.model_dump(mode="json")},
            {},
        )
        self.selected, self.rotation = selected, rotation
        self.scheduler.clear_override()
        self._replan()

    # -- apps ----------------------------------------------------------------------------

    async def set_app_config(self, app_id: str, raw: dict[str, Any]) -> InstalledApp:
        app = self.registry.get(app_id)
        try:
            config = app.validate_config(raw)
        except ValidationError as exc:
            raise ConfigInvalidError(_config_errors(exc, ("body", "config"))) from exc
        try:
            updated = app.with_config(config)
        except Exception as exc:
            log.exception("app %s rejected its config", app_id, extra={"app_id": app_id})
            raise SettingsError(f"{app.manifest.name} rejected the config: {exc}") from exc
        record = AppRecord(self.is_enabled(app_id), _stored_config(config))
        await asyncio.to_thread(self.store.put_app, app_id, record)
        await self.engine.reconfigure(updated)
        self.events.emit("settings.changed", f"{app.manifest.name} settings saved", app=app_id)
        return updated

    async def set_app_enabled(self, app_id: str, *, enabled: bool) -> None:
        app = self.registry.get(app_id)
        record = AppRecord(enabled, _stored_config(app.plugin.config))
        await asyncio.to_thread(self.store.put_app, app_id, record)
        if self._enabled.get(app_id) != enabled:
            self._enabled[app_id] = enabled
            state = "enabled" if enabled else "disabled"
            self.events.emit("settings.changed", f"{app.manifest.name} {state}", app=app_id)
        self._replan()

    # -- diagnostics ---------------------------------------------------------------------

    def start_test_pattern(self, seconds: float) -> Override:
        width, height = self.display_settings.logical_size
        if TEST_PATTERN_APP not in self.registry.apps or not self.can_render(
            TEST_PATTERN_APP, width, height
        ):
            raise SettingsError("the test pattern app is not available")
        return self.scheduler.override(TEST_PATTERN_APP, seconds, "test pattern")

    def stop_test_pattern(self) -> bool:
        return self.scheduler.clear_override()

    # -- secrets -------------------------------------------------------------------------

    async def set_secret(self, name: str, value: str) -> None:
        await asyncio.to_thread(self.store.put_secret, name, value, self.clock.now())
        self.events.emit("settings.changed", f"Credential {name} set")
        await self.engine.restart_running()  # apps read credentials in start()

    async def delete_secret(self, name: str) -> bool:
        deleted = await asyncio.to_thread(self.store.delete_secret, name)
        if deleted:
            self.events.emit("settings.changed", f"Credential {name} cleared")
            await self.engine.restart_running()
        return deleted

    # -- backup and restore --------------------------------------------------------------

    def backup(self) -> Backup:
        return Backup(
            created_at=self.clock.now(),
            pixelhub_version=__version__,
            display=self.display_settings,
            panel=self.panel.settings,
            general=self.general,
            data=self.data,
            rotation=self.rotation,
            selected=self.selected,
            apps={
                app_id: AppBackup(
                    enabled=self.is_enabled(app_id), config=_stored_config(app.plugin.config)
                )
                for app_id, app in self.registry.apps.items()
            },
        )

    async def restore(self, backup: Backup) -> RestoreResult:
        """Validate everything first; then write in one transaction and apply."""
        errors: list[dict[str, Any]] = []
        updated: dict[str, InstalledApp] = {}
        records: dict[str, AppRecord] = {}
        for app_id, entry in backup.apps.items():
            if app_id not in self.registry.apps:
                continue
            app = self.registry.apps[app_id]
            try:
                config = app.validate_config(entry.config)
                updated[app_id] = app.with_config(config)
            except ValidationError as exc:
                errors.extend(_config_errors(exc, ("body", "apps", app_id, "config")))
                continue
            except Exception as exc:  # noqa: BLE001 - plugin code; reported as a field error
                errors.append(
                    {"loc": ["body", "apps", app_id, "config"], "msg": str(exc), "type": "plugin"}
                )
                continue
            records[app_id] = AppRecord(entry.enabled, _stored_config(config))
        if errors:
            raise ConfigInvalidError(errors)
        width, height = backup.display.logical_size
        if not self.can_render(IDLE_APP, width, height):
            raise SettingsError(f"the backup's display size {width}x{height} is too small")
        panel = backup.panel
        if panel.enabled and (backup.display.width, backup.display.height) != panel.size:
            raise SettingsError(
                f"the backup's display size does not match its LED panel layout {panel.describe()}"
            )
        unknown = sorted({i.app for i in backup.rotation.items} - set(self.registry.apps))
        rotation = backup.rotation.model_copy(
            update={"items": tuple(i for i in backup.rotation.items if i.app not in unknown)}
        )
        settings: dict[str, BaseModel] = {
            "display": backup.display,
            "panel": panel,
            "general": backup.general,
            "data": backup.data,
            "rotation": rotation,
            "selected": backup.selected,
        }
        await asyncio.to_thread(
            self.store.replace_configuration,
            {key: value.model_dump(mode="json") for key, value in settings.items()},
            records,
        )
        self.display_settings, self.general = backup.display, backup.general
        self.rotation, self.selected = rotation, backup.selected
        for app_id, record in records.items():
            self._enabled[app_id] = record.enabled
            await self.engine.reconfigure(updated[app_id])
        self.engine.set_brightness(backup.display.brightness)
        self.panel.update(panel, backup.display)
        self.engine.set_preferences(preferences_from(backup.general))
        self.data = backup.data
        if self.providers.set_simulation(backup.data.simulate, backup.data.overrides()):
            self.engine.request_render_all()
        self._replan()
        skipped = sorted(set(backup.apps) - set(records))
        self.events.emit("settings.changed", "Settings restored from backup")
        return RestoreResult(restored_apps=sorted(records), skipped_apps=skipped)
