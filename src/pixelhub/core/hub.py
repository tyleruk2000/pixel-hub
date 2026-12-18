"""The hub: one object that owns the store, registry, engine, scheduler and auth,
and applies every management change live (no restarts).

The API layer only translates HTTP to calls on this class. Settings are read
from the store once at start and cached here; each change is validated,
written (only if it differs), then applied to the running system.
"""

from __future__ import annotations

import asyncio
import logging
import math
import zoneinfo
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, TypeVar
from urllib.parse import urlsplit

from pydantic import BaseModel, ValidationError

from pixelhub import __version__
from pixelhub.apps.alert import AlertApp, AlertContent, Announcement, draw_announcement
from pixelhub.apps.setup import SetupScreenApp, SetupScreenConfig
from pixelhub.auth import AuthService
from pixelhub.core.appdata import AppData
from pixelhub.core.applogs import AppLogs
from pixelhub.core.backup import OPTIONAL_SECTIONS, AppBackup, Backup, RestoreResult
from pixelhub.core.clients import DisplayClients
from pixelhub.core.devices import DeviceService
from pixelhub.core.errors import ConfigInvalidError, RateLimitedError, SettingsError
from pixelhub.core.events import EventLog, Level
from pixelhub.core.https import HttpsService
from pixelhub.core.network import NetworkService, public_address
from pixelhub.core.panel import PanelService
from pixelhub.core.system import SystemMonitor, primary_address
from pixelhub.core.targets import TargetService
from pixelhub.core.watch import Watched
from pixelhub.dashboards.service import DashboardService
from pixelhub.devices.discovery import Advertiser, DiscoverySettings, DiscoveryStatus
from pixelhub.devices.targets import MAIN_TARGET, MainTarget
from pixelhub.engine import ActionUnavailableError, AppServices, Engine, UnsupportedGeometryError
from pixelhub.engine.tasks import cancel_and_wait, spawn
from pixelhub.integrations.mqtt.bridge import DisplayInfo, DisplayPort
from pixelhub.integrations.mqtt.link import AppTopicLink
from pixelhub.integrations.ratelimit import TokenBucket
from pixelhub.integrations.service import Integrations
from pixelhub.integrations.settings import CustomSources, HomeAssistantSettings, MqttSettings
from pixelhub.integrations.simbridge import service as sim_bridge
from pixelhub.net.address import WILDCARD_HOSTS, PublicAddress, in_container
from pixelhub.net.settings import NetworkSettings, TlsSettings
from pixelhub.providers import ProviderManager, ProviderState, ProviderStatus
from pixelhub.registry import AppRegistry, InstalledApp, build_registry
from pixelhub.scheduler import (
    ALERT_APP,
    AutomationSettings,
    Override,
    Pin,
    Plan,
    Scheduler,
    Submission,
)
from pixelhub.scheduler.localtime import host_zone
from pixelhub.scheduler.model import StoredPin, reference_errors
from pixelhub.scheduler.solar import SunTimes, sun_times
from pixelhub.sdk import ActionError, Location, NoConfig, Preferences
from pixelhub.sdk.events import AppEvent, priority_name
from pixelhub.sdk.topics import MQTT_PROVIDER
from pixelhub.settings import (
    IDLE_APP,
    DataSettings,
    DisplaySettings,
    GeneralSettings,
    PanelSettings,
)
from pixelhub.store import AppRecord, Store, TargetRecord

if TYPE_CHECKING:
    from collections.abc import Coroutine, Iterable
    from datetime import date, datetime, tzinfo
    from pathlib import Path

    from pixelhub.clock import Clock
    from pixelhub.config import BootConfig
    from pixelhub.engine.runtime import AppRuntime
    from pixelhub.render import Canvas
    from pixelhub.sdk import AppAction, AppPlugin, RenderContext

log = logging.getLogger(__name__)

SETUP_APP = "setup"
TEST_PATTERN_APP = "testpattern"
SETUP_CODE_FILE = "setup-code"
ACTION_RATE = 2.0
ACTION_BURST = 10
"""Per app: app actions from the API, MQTT and buttons share one token bucket."""

M = TypeVar("M", bound=BaseModel)

__all__ = ["ConfigInvalidError", "DisplayState", "Hub", "SettingsError", "open_hub"]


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


def setup_address(address: PublicAddress, port: int) -> str:
    """The setup screen's "open in a browser" line: ``host:port``, or in a container
    (whose own address is unreachable) the port on this device's address."""
    return address.host_port or f"THIS DEVICE'S IP:{port}"


def open_hub(boot: BootConfig, *, builtins: Iterable[type[AppPlugin[Any]]], clock: Clock) -> Hub:
    """Open the store, load plugins with their stored configs and build the hub."""
    store = Store.open(boot.data_dir)
    try:
        auth = AuthService(store, clock.now)
        system: list[AppPlugin[Any]] = []
        network = load_setting(store.settings(), "network", NetworkSettings)
        if auth.setup_code is not None:
            address = setup_address(
                public_address(network, boot, container=in_container()), boot.port
            )
            system.append(SetupScreenApp(SetupScreenConfig(address=address, code=auth.setup_code)))
            _write_setup_code(boot.data_dir / SETUP_CODE_FILE, auth.setup_code)
            log.warning(
                "first-run setup: open http://%s/ and enter setup code %s "
                "(also shown on the display and in %s)",
                address,
                auth.setup_code,
                boot.data_dir / SETUP_CODE_FILE,
            )
        alert = AlertApp(NoConfig())
        system.append(alert)
        configs = {app_id: record.config for app_id, record in store.apps().items()}
        registry = build_registry(
            builtins, plugin_dir=boot.plugin_dir, configs=configs, system=system
        )
        hub = Hub(
            boot=boot, store=store, registry=registry, auth=auth, clock=clock, network=network
        )
    except BaseException:
        store.close()
        raise
    alert.feed = hub.alert_content
    return hub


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
        network: NetworkSettings | None = None,
    ) -> None:
        self.boot = boot
        self.store = store
        self.registry = registry
        self.auth = auth
        self.clock = clock
        stored = store.settings()
        self.display_settings = load_setting(stored, "display", DisplaySettings)
        self.general = load_setting(stored, "general", GeneralSettings)
        self.automation = load_setting(stored, "automation", AutomationSettings)
        self.pin = load_setting(stored, "pin", StoredPin)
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
        self.app_data = AppData(store, boot.data_dir, clock.now)
        self.engine = Engine(
            registry,
            clock=clock,
            brightness=self.display_settings.brightness,
            preferences=preferences_from(self.general),
            on_error=self._app_error,
            services=AppServices(
                self.providers,
                self._secret,
                self._from_app,
                sources=lambda ref: self.integrations.resolve(ref),  # noqa: PLW0108 - built below
                storage=self.app_data.storage,
                cache=self.app_data.cache,
                topics=lambda: self.topic_link,
            ),
        )
        self.scheduler = Scheduler(
            self._plan(),
            clock=clock,
            idle_app=IDLE_APP,
            on_switch=self._switched,
            on_brightness=self._brightness_changed,
            on_announce=self.engine.request_render_all,
        )
        self.engine.set_brightness(self.scheduler.brightness)
        self.engine.set_overlay(self._announce_overlay)
        self.display = Watched(self._display_state())
        self.panel = PanelService(
            load_setting(stored, "panel", PanelSettings),
            self._shown_display(),
            engine=self.engine,
            display=self.display,
            events=self.events,
        )
        self.main_target = load_setting(stored, "main_target", MainTarget)
        self.targets = TargetService(self)
        self.dashboards = DashboardService(self)
        self.devices = DeviceService(
            self,
            self.targets,
            brightness=lambda: self.scheduler.brightness,
            zone=self._zone,
        )
        self.devices.load()
        self.sim_bridge = sim_bridge.SimBridgeService(store, clock.now)
        sim_bridge.bind(self.sim_bridge)
        self.integrations = Integrations(
            store=store,
            now=clock.now,
            data_dir=boot.data_dir,
            server_id=self.devices.server_id,
            emit=self._from_app,
            sources_changed=self.engine.restart_running,
        )
        self.topic_link = AppTopicLink(
            self.integrations.mqtt, lambda: self.providers.is_simulated(MQTT_PROVIDER)
        )
        self.integrations.attach_display(
            DisplayPort(
                info=self._display_info,
                show=self.select_app,
                set_brightness=self._set_brightness,
                raise_event=lambda event: self.app_event(event).outcome,
                spawn=self._background,
                run_action=self._remote_action,
            )
        )
        self.discovery_settings = load_setting(stored, "discovery", DiscoverySettings)
        self.network = NetworkService(store, boot, network or NetworkSettings())
        self.https = HttpsService(
            store,
            boot.data_dir,
            clock.now,
            load_setting(stored, "tls", TlsSettings),
            public_host=self._public_host,
        )
        host = boot.host
        self.discovery = Advertiser(
            boot.port,
            self.devices.server_id,
            primary_address() if host in WILDCARD_HOSTS else host.strip("[]"),
            url=self.network.address().url,
        )
        self._scheduler_task: asyncio.Task[None] | None = None
        self._commands: set[asyncio.Task[None]] = set()
        self._action_buckets: dict[str, TokenBucket] = {}

    # -- lifecycle -----------------------------------------------------------------------

    async def start(self) -> None:
        logging.getLogger().addHandler(self.app_logs)
        self.providers.start()
        await self.integrations.start()
        self._scheduler_task = spawn(self.scheduler.run(), name="pixelhub-scheduler")
        self.panel.start()
        self.targets.start()
        self.devices.start()
        await self.discovery.apply(self.discovery_settings)
        await self._run_event_sources()
        await self.https.start()

    async def stop(self) -> None:
        if self._scheduler_task is not None:
            await cancel_and_wait(self._scheduler_task)
        await self.https.stop()
        await self.discovery.stop()
        await self.devices.stop()
        await self.targets.stop()
        await self.panel.stop()
        await self.dashboards.close()
        await self.engine.shutdown()
        await self.app_data.close()
        await self.integrations.stop()
        if sim_bridge.current() is self.sim_bridge:
            sim_bridge.bind(None)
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

    def timezone(self) -> tzinfo:
        """The configured zone, else the host's: schedules and night mode follow it."""
        zone = preferences_from(self.general).timezone
        return zone if zone is not None else host_zone(self.clock.now())

    def _zone(self) -> tuple[tzinfo, str | None]:
        """The zone devices keep local time in, with its IANA name if known."""
        zone = self.timezone()
        return zone, self.general.timezone or getattr(zone, "key", None)

    def main_next_change(self) -> datetime | None:
        """When the main display may next switch app by itself (for devices following it)."""
        return self.scheduler.status().next_change_at

    def _plan(self) -> Plan:
        width, height = self.display_settings.logical_size
        available = tuple(
            app_id
            for app_id in self.registry.apps
            if self.is_enabled(app_id) and self.can_render(app_id, width, height)
        )
        pin = Pin(self.pin.app, self.pin.until) if self.pin.app is not None else None
        return Plan(
            available,
            self.automation,
            timezone=self.timezone(),
            location=preferences_from(self.general).location,
            pin=pin,
            brightness=self.display_settings.brightness,
        )

    def _shown_display(self) -> DisplaySettings:
        """The display settings with the brightness the schedule sets now."""
        return self.display_settings.model_copy(update={"brightness": self.scheduler.brightness})

    def _display_state(self) -> DisplayState:
        width, height = self.display_settings.logical_size
        app = SETUP_APP if self.auth.setup_required else self.scheduler.active
        return DisplayState(app, width, height, self.scheduler.brightness)

    def _replan(self) -> None:
        self.scheduler.set_plan(self._plan())
        self.display.set(self._display_state())

    def _switched(self, app_id: str, reason: str) -> None:
        name = self.registry.resolve(app_id).manifest.name
        self.events.emit("app.switched", f"Showing {name} ({reason})", app=app_id)
        self.display.set(self._display_state())
        self.integrations.bridge.display_changed()

    def _public_host(self) -> str | None:
        """The public address's host, for HTTPS certificates."""
        url = self.network.address().url
        return urlsplit(url).hostname if url else None

    def _display_info(self) -> DisplayInfo:
        """For the MQTT state bridge and Home Assistant discovery."""
        return DisplayInfo(
            self.display.value.app, self.scheduler.brightness, self._plan().available
        )

    async def _set_brightness(self, brightness: int) -> None:
        await self.set_display(self.display_settings.model_copy(update={"brightness": brightness}))

    def _background(self, coro: Coroutine[Any, Any, None]) -> None:
        """Run a command from an integration; failures are logged, not raised."""

        async def guarded() -> None:
            try:
                await coro
            except SettingsError as exc:
                log.warning("integration command refused: %s", exc)

        task = spawn(guarded(), name="pixelhub-command")
        self._commands.add(task)
        task.add_done_callback(self._commands.discard)

    async def _remote_action(self, app_id: str, action_id: str) -> None:
        """An app action from MQTT: refusals are logged, never raised."""
        try:
            await self.run_action(app_id, action_id, source="mqtt")
        except (LookupError, RuntimeError, ActionError) as exc:
            log.warning("MQTT action %s/%s refused: %s", app_id, action_id, exc)

    def _brightness_changed(self, brightness: int) -> None:
        self.engine.set_brightness(brightness)
        self.panel.update(self.panel.settings, self._shown_display())
        self.display.set(self._display_state())
        self.integrations.bridge.display_changed()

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
        self._replan()
        self.engine.set_brightness(self.scheduler.brightness)
        self.panel.update(self.panel.settings, self._shown_display())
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
        if resized:
            self._replan()
        self.panel.update(settings, self._shown_display())
        if old != settings:
            restart = " (restart required)" if self.panel.restart_reasons() else ""
            self.events.emit("settings.changed", f"LED panel settings saved{restart}")

    async def set_general(self, settings: GeneralSettings) -> None:
        await self._put("general", settings)
        changed = settings != self.general
        moved = settings.location != self.general.location
        self.general = settings
        self.engine.set_preferences(preferences_from(settings))
        self._replan()  # schedules follow the zone; sunrise and sunset the location
        await self.devices.refresh_all()  # devices keep local time in the zone
        if moved:  # apps subscribe for a place in start(): let them subscribe again
            await self.engine.restart_running()
        if changed:
            self.events.emit("settings.changed", "Location, time zone and units updated")

    async def set_discovery(self, settings: DiscoverySettings) -> DiscoveryStatus:
        """Advertise the device API by mDNS, or stop; applied live."""
        await self._put("discovery", settings)
        changed = settings != self.discovery_settings
        self.discovery_settings = settings
        status = await self.discovery.apply(settings)
        if changed:
            self.events.emit(
                "settings.changed", f"Device discovery {status.state.replace('_', ' ')}"
            )
        return status

    async def set_network(self, settings: NetworkSettings) -> None:
        """The public address and flasher link; mDNS advertises the new address."""
        if await self.network.save(settings):
            await self.discovery.readvertise(self.network.address().url)
            self.events.emit("settings.changed", "Network settings saved")

    async def set_https(self, settings: TlsSettings) -> None:
        changed = settings != self.https.settings
        await self.https.set(settings)
        if changed:
            state = f"on, port {settings.port}" if settings.enabled else "off"
            self.events.emit("settings.changed", f"HTTPS {state}")

    async def set_main_target(self, name: str, group: str) -> None:
        """The main display's name and group (its other settings are the display settings)."""
        target = MainTarget(name=name, group=group)
        await self._put("main_target", target)
        if target != self.main_target:
            self.main_target = target
            self.events.emit("settings.changed", f"Main display renamed {name}")

    async def set_automation(self, settings: AutomationSettings) -> None:
        """Playlists, schedule rules, event triggers, night mode and the brightness schedule."""
        errors = reference_errors(
            settings,
            set(self.registry.apps),
            has_location=preferences_from(self.general).location is not None,
        )
        # Check and publish the playlist set under the same lock as screen assignments.
        async with self.devices.configuration_lock:
            for playlist in self.automation.playlists:
                if settings.playlist(playlist.id) is None and (
                    users := self.targets.playlist_users(playlist.id)
                ):
                    errors.append(
                        {
                            "loc": ["body", "playlists"],
                            "type": "reference",
                            "msg": f"Playlist {playlist.name!r} is used by {', '.join(users)}. "
                            "Reassign those screens before deleting it.",
                        }
                    )
            if errors:
                raise ConfigInvalidError(errors)
            await self._put("automation", settings)
            changed = settings != self.automation
            self.automation = settings
        self._replan()
        self.targets.poke_all()  # playlists may have changed
        await self._run_event_sources()
        if changed:
            self.events.emit(
                "settings.changed",
                f"Automation saved: {len(settings.playlists)} playlist(s), "
                f"{len(settings.rules)} rule(s), {len(settings.triggers)} trigger(s)",
            )

    async def select_app(self, app_id: str) -> None:
        """Show ``app_id`` now and keep it until the next schedule boundary ("pin").

        Diagnostics and non-critical interruptions end; later events still interrupt.
        """
        app = self.registry.get(app_id)
        width, height = self.display_settings.logical_size
        if not self.is_enabled(app_id):
            raise SettingsError(f"{app.manifest.name} is disabled; enable it first")
        if not self.can_render(app_id, width, height):
            raise SettingsError(f"{app.manifest.name} cannot render at {width}x{height}")
        pin = StoredPin(app=app_id, until=self.scheduler.pin_boundary())
        await self._put("pin", pin)
        self.pin = pin
        self.scheduler.clear_override()
        self.scheduler.dismiss_all()
        self._replan()

    async def resume_schedule(self) -> None:
        """End a pin: the schedule decides again."""
        await self._put("pin", StoredPin())
        self.pin = StoredPin()
        self._replan()

    # -- events --------------------------------------------------------------------------

    def _from_app(self, event: AppEvent) -> None:
        self.app_event(event)

    def app_event(self, event: AppEvent) -> Submission:
        """An event from an app (``ctx.emit_event``) or the API: the triggers decide."""
        result = self.scheduler.submit(event)
        self.integrations.bridge.event_raised(event, result.outcome)
        level: Level = "warning" if event.critical else "info"
        self.events.emit(
            "automation",
            f"{event.source}/{event.kind}: {event.title} ({result.outcome})",
            level=level,
            app=event.source if event.source in self.registry.apps else None,
        )
        return result

    def dismiss_event(self) -> bool:
        return self.scheduler.dismiss()

    def announcement(self) -> Announcement | None:
        """The takeover being announced on the main display, if any."""
        pending = self.scheduler.status().pending
        if pending is None or pending.starts_at is None:
            return None
        left = max(0.0, (pending.starts_at - self.clock.now()).total_seconds())
        app = self.registry.apps.get(pending.app)
        named = app is not None and pending.app != ALERT_APP
        label = app.manifest.name if app is not None and named else pending.event.title
        return Announcement(label, math.ceil(left), priority_name(pending.event.priority))

    def _announce_overlay(self, canvas: Canvas, ctx: RenderContext, app_id: str) -> None:
        if app_id != self.display.value.app:
            return
        announcement = self.announcement()
        if announcement is not None:
            draw_announcement(canvas, ctx, announcement)

    def pending_choice(self, choice: Literal["stay", "go"], source: str) -> bool:
        """Stay on the current screen, or go to the announced takeover now."""
        item = self.scheduler.stay() if choice == "stay" else self.scheduler.go_now()
        if item is None:
            return False
        what = "stayed" if choice == "stay" else "go now"
        self.events.emit("automation", f"{item.event.title}: {what} ({source})")
        return True

    def takeover_input(self, action: str) -> str | None:
        """Display input while a takeover is announced: a tap stays, a swipe goes."""
        choice: Literal["stay", "go"] | None = (
            "stay" if action == "select" else "go" if action in ("next", "previous") else None
        )
        if choice is None or not self.pending_choice(choice, "input"):
            return None
        return choice

    def sun_today(self) -> tuple[date, SunTimes] | None:
        """Today's sunrise and sunset at the configured location (None without one)."""
        location = preferences_from(self.general).location
        if location is None:
            return None
        today = self.clock.now().astimezone(self.timezone()).date()
        return today, sun_times(today, location.latitude, location.longitude)

    def alert_content(self) -> AlertContent | None:
        """What the alert screen shows: the current interruption, if it is an alert."""
        interruption = self.scheduler.status().interruption
        if interruption is None or interruption.app != ALERT_APP:
            return None
        event = interruption.event
        source = self.registry.apps.get(event.source)
        label = source.manifest.name if source is not None else interruption.trigger_name
        return AlertContent(label, event.title, event.detail, priority_name(event.priority))

    async def _run_event_sources(self) -> None:
        """Apps that enabled triggers listen to run in the background, to notice events."""
        sources = {
            t.source
            for t in self.automation.triggers
            if t.enabled and t.source is not None and self.is_enabled(t.source)
        }
        await self.engine.keep_running(sources)

    # -- apps ----------------------------------------------------------------------------

    def configured_app(
        self,
        app_id: str,
        raw: dict[str, Any],
        *,
        prefix: tuple[str | int, ...] = ("body", "config"),
    ) -> InstalledApp:
        """Build an independent instance and report validation errors at the submitted fields."""
        app = self.registry.get(app_id)
        try:
            config = app.validate_config(raw)
        except ValidationError as exc:
            raise ConfigInvalidError(_config_errors(exc, prefix)) from exc
        try:
            return app.with_config(config)
        except Exception as exc:
            log.exception("app %s rejected its config", app_id, extra={"app_id": app_id})
            raise SettingsError(f"{app.manifest.name} rejected the config: {exc}") from exc

    async def set_app_config(self, app_id: str, raw: dict[str, Any]) -> InstalledApp:
        updated = self.configured_app(app_id, raw)
        record = AppRecord(self.is_enabled(app_id), _stored_config(updated.plugin.config))
        await asyncio.to_thread(self.store.put_app, app_id, record)
        await self.engine.reconfigure(updated)
        self.events.emit("settings.changed", f"{updated.manifest.name} settings saved", app=app_id)
        return updated

    def target_app_runtime(self, target_id: str, app_id: str) -> tuple[AppRuntime, bool]:
        """Select the saved instance without starting the app or touching its providers."""
        self.registry.get(app_id)  # Never offer system apps as management controls.
        if target_id != MAIN_TARGET:
            runtime = self.devices.runtime(target_id)
            if (instance := runtime.instances.get(app_id)) is not None:
                return instance, False
        return self.engine.shared_runtime(app_id), True

    async def run_action(
        self,
        app_id: str,
        action_id: str,
        *,
        source: str = "api",
        target_id: str | None = None,
        inherited: bool | None = None,
        revision: str | None = None,
    ) -> AppAction:
        """Run an app action (``POST /api/apps/{id}/actions/{action}``, MQTT ``set/action``).

        Raises ``UnknownActionError``, ``ActionUnavailableError``, ``RateLimitedError``,
        ``AppStartError`` or the app's ``ActionError``.
        """
        app = self.registry.get(app_id)
        if not self.is_enabled(app_id):
            raise ActionUnavailableError(f"{app.manifest.name} is disabled; enable it first")
        instance = None
        if target_id is not None:
            instance, shared = self.target_app_runtime(target_id, app_id)
            if inherited != shared or revision != instance.revision:
                raise ActionUnavailableError("App settings changed. Review the controls again.")
        bucket = self._action_buckets.setdefault(app_id, TokenBucket(ACTION_RATE, ACTION_BURST))
        if not bucket.take():
            raise RateLimitedError("too many actions; slow down", bucket.retry_after())
        action = await self.engine.run_action(
            app_id,
            action_id,
            source=source,
            instance=instance,
            target_id=target_id,
            revision=revision,
        )
        scope = f"{target_id}: " if target_id and not inherited else ""
        self.events.emit(
            "app.action", f"{scope}{app.manifest.name}: {action.label} ({source})", app=app_id
        )
        return action

    async def set_app_enabled(self, app_id: str, *, enabled: bool) -> None:
        app = self.registry.get(app_id)
        record = AppRecord(enabled, _stored_config(app.plugin.config))
        await asyncio.to_thread(self.store.put_app, app_id, record)
        if self._enabled.get(app_id) != enabled:
            self._enabled[app_id] = enabled
            state = "enabled" if enabled else "disabled"
            self.events.emit("settings.changed", f"{app.manifest.name} {state}", app=app_id)
        self._replan()
        self.targets.poke_all()
        await self._run_event_sources()
        self.integrations.bridge.display_changed()  # the app list Home Assistant offers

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
        await self.integrations.secrets_changed()
        await self.engine.restart_running()  # apps read credentials in start()

    async def delete_secret(self, name: str) -> bool:
        deleted = await asyncio.to_thread(self.store.delete_secret, name)
        if deleted:
            self.events.emit("settings.changed", f"Credential {name} cleared")
            await self.integrations.secrets_changed()
            await self.engine.restart_running()
        return deleted

    # -- backup and restore --------------------------------------------------------------

    def backup(self) -> Backup:
        mqtt, homeassistant, custom = self.integrations.for_backup()
        return Backup(
            created_at=self.clock.now(),
            pixelhub_version=__version__,
            display=self.display_settings,
            panel=self.panel.settings,
            general=self.general,
            data=self.data,
            automation=self.automation,
            main_target=self.main_target,
            targets=[runtime.target for runtime in self.targets.all()],
            mqtt=mqtt,
            homeassistant=homeassistant,
            custom_sources=custom,
            discovery=self.discovery_settings,
            network=self.network.settings,
            tls=self.https.settings,
            dashboards=self.dashboards.for_backup(),
            browser_screens=self.dashboards.screens(),
            apps={
                app_id: AppBackup(
                    enabled=self.is_enabled(app_id), config=_stored_config(app.plugin.config)
                )
                for app_id, app in self.registry.apps.items()
            },
        )

    async def restore(self, backup: Backup) -> RestoreResult:
        """Validate everything first; then write in one transaction and apply."""
        updated, records = self._restorable_apps(backup)
        width, height = backup.display.logical_size
        if not self.can_render(IDLE_APP, width, height):
            raise SettingsError(f"the backup's display size {width}x{height} is too small")
        panel = backup.panel
        if panel.enabled and (backup.display.width, backup.display.height) != panel.size:
            raise SettingsError(
                f"the backup's display size does not match its LED panel layout {panel.describe()}"
            )
        automation = backup.restorable_automation(set(self.registry.apps))
        reference = reference_errors(
            automation,
            set(self.registry.apps),
            has_location=preferences_from(backup.general).location is not None,
            prefix=["automation"],
        )
        if reference:
            raise ConfigInvalidError(reference)
        targets = backup.restorable_targets(set(self.registry.apps), automation)
        for index, target in enumerate(targets):
            configs = {
                app_id: self.configured_app(
                    app_id, raw, prefix=("body", "targets", index, "app_configs", app_id)
                ).plugin.config.model_dump(mode="json")
                for app_id, raw in target.app_configs.items()
                if app_id in self.registry.apps
            }
            targets[index] = target.model_copy(update={"app_configs": configs})
        sections, notes = self._restorable_sections(backup)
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
        async with self.devices.configuration_lock:
            await asyncio.to_thread(
                self.store.replace_configuration,
                {key: value.model_dump(mode="json") for key, value in settings.items()},
                records,
                [TargetRecord(t.id, t.model_dump(mode="json")) for t in targets],
            )
            self.main_target = backup.main_target
            self.display_settings, self.general = backup.display, backup.general
            self.automation, self.pin = automation, StoredPin()
            for app_id, record in records.items():
                self._enabled[app_id] = record.enabled
                await self.engine.reconfigure(updated[app_id])
            self.engine.set_preferences(preferences_from(backup.general))
            self.data = backup.data
            if self.providers.set_simulation(backup.data.simulate, backup.data.overrides()):
                self.engine.request_render_all()
            self._replan()
            self.engine.set_brightness(self.scheduler.brightness)
            self.panel.update(panel, self._shown_display())
            await self.devices.restored(targets)
        await self._run_event_sources()
        await self._apply_restored_sections(sections)
        if backup.dashboards is not None:
            notes = notes + await self.dashboards.restore(backup.dashboards, backup.browser_screens)
        skipped = sorted(set(backup.apps) - set(records))
        self.events.emit("settings.changed", "Settings restored from backup")
        return RestoreResult(
            restored_apps=sorted(records),
            skipped_apps=skipped,
            restored_sections=sorted(sections),
            unchanged_sections=sorted(set(OPTIONAL_SECTIONS) - set(sections)),
            notes=notes,
        )

    def _restorable_apps(
        self, backup: Backup
    ) -> tuple[dict[str, InstalledApp], dict[str, AppRecord]]:
        """Each installed app's restored instance and record; every config error at once."""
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
        return updated, records

    def _restorable_sections(self, backup: Backup) -> tuple[dict[str, BaseModel], list[str]]:
        """The version 4 sections to write, and what the owner must do afterwards."""
        sections = backup.present()
        notes: list[str] = []
        if backup.custom_sources is not None:
            custom, hook_notes = self.integrations.restorable(backup.custom_sources)
            sections["custom_sources"] = custom
            notes += hook_notes
        notes += self.integrations.missing_credentials(
            backup.mqtt, backup.homeassistant, backup.custom_sources
        )
        if backup.tls is not None and backup.tls.enabled and backup.tls.mode == "imported":
            notes.append("HTTPS uses an imported certificate: upload it again here")
        return sections, notes

    async def _apply_restored_sections(self, sections: dict[str, BaseModel]) -> None:
        """Apply the version 4 sections a restore has written."""

        def get(name: str, model: type[M]) -> M | None:
            value = sections.get(name)
            return value if isinstance(value, model) else None

        await self.integrations.apply_restored(
            get("mqtt", MqttSettings),
            get("homeassistant", HomeAssistantSettings),
            get("custom_sources", CustomSources),
        )
        if (discovery := get("discovery", DiscoverySettings)) is not None:
            self.discovery_settings = discovery
            await self.discovery.apply(discovery)
        if (network := get("network", NetworkSettings)) is not None:
            self.network.settings = network
            await self.discovery.readvertise(self.network.address().url)
        if (tls_settings := get("tls", TlsSettings)) is not None:
            self.https.settings = tls_settings
            await self.https.apply()
