"""Publishing PixelHub's state over MQTT, accepting commands, and Home Assistant discovery.

Under ``<base>/<instance>`` (default ``pixelhub/main``):

| topic | direction | payload |
|---|---|---|
| ``status`` | out, retained | ``online``; ``offline`` as the last will and on a clean stop |
| ``app`` | out, retained | the app id on the main display |
| ``brightness`` | out, retained | 0-100 |
| ``event`` | out | JSON of each event raised (``publish_events``) |
| ``set/app`` | in (commands) | an app id: show it now (a pin, as "Show now") |
| ``set/brightness`` | in (commands) | 0-100 |
| ``set/event`` | in (commands) | JSON like ``POST /api/events`` |
| ``set/action`` | in (commands) | ``<app>/<action>``, e.g. ``timers/start`` (app actions) |
| ``notify`` | in (commands) | plain text: raised as an event with that title |

Commands are off unless the owner turns them on, are validated exactly as the
REST API validates them, and share a token bucket (``COMMAND_RATE`` per second,
``COMMAND_BURST``); events then pass the owner's triggers with their own
cooldowns and caps. Anyone who can publish to the broker can use them.

Home Assistant discovery (verified against home-assistant.io "MQTT" and the
select, number and notify platform pages): one retained device-based discovery
message at ``<prefix>/device/<object id>/config`` with ``device``, ``origin``,
``availability`` and ``components`` (a select for the app and a number for
brightness when commands are on, sensors otherwise, and a notify entity).
It is republished whenever Home Assistant announces itself on
``<prefix>/status`` and removed (empty retained payload) when turned off.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from pixelhub import __version__
from pixelhub.integrations.ratelimit import TokenBucket
from pixelhub.sdk.events import AppEvent

if TYPE_CHECKING:
    from pixelhub.integrations.mqtt.client import MqttClient, Watch
    from pixelhub.integrations.mqtt.topics import Message
    from pixelhub.integrations.settings import MqttSettings

log = logging.getLogger(__name__)

COMMAND_RATE = 1.0
COMMAND_BURST = 5
SOURCE = "mqtt"
PROJECT_URL = "https://github.com/tyleruk2000/pixel-hub"


@dataclass(frozen=True, slots=True)
class DisplayInfo:
    app: str
    brightness: int
    apps: tuple[str, ...]
    """Enabled apps the display can show (the select's options)."""


@dataclass(frozen=True, slots=True)
class DisplayPort:
    """What the bridge may read and do; the hub supplies these."""

    info: Callable[[], DisplayInfo]
    show: Callable[[str], Coroutine[Any, Any, None]]
    set_brightness: Callable[[int], Coroutine[Any, Any, None]]
    raise_event: Callable[[AppEvent], str]
    """Returns the outcome (shown, queued, cooldown...)."""
    spawn: Callable[[Coroutine[Any, Any, None]], None]
    run_action: Callable[[str, str], Coroutine[Any, Any, None]] | None = None
    """Runs an app action; failures are the hub's to log."""


def discovery_payload(settings: MqttSettings, server_id: str, info: DisplayInfo) -> dict[str, Any]:
    prefix = settings.state_prefix
    unique = f"pixelhub_{server_id}_{settings.instance}"
    components: dict[str, Any] = {}
    if settings.accept_commands:
        components["app"] = {
            "platform": "select",
            "name": "App",
            "unique_id": f"{unique}_app",
            "state_topic": f"{prefix}/app",
            "command_topic": f"{prefix}/set/app",
            "options": list(info.apps),
            "icon": "mdi:view-dashboard",
        }
        components["brightness"] = {
            "platform": "number",
            "name": "Brightness",
            "unique_id": f"{unique}_brightness",
            "state_topic": f"{prefix}/brightness",
            "command_topic": f"{prefix}/set/brightness",
            "min": 0,
            "max": 100,
            "step": 1,
            "mode": "slider",
            "unit_of_measurement": "%",
            "icon": "mdi:brightness-6",
        }
        components["notify"] = {
            "platform": "notify",
            "name": "Message",
            "unique_id": f"{unique}_notify",
            "command_topic": f"{prefix}/notify",
        }
    else:
        components["app"] = {
            "platform": "sensor",
            "name": "App",
            "unique_id": f"{unique}_app",
            "state_topic": f"{prefix}/app",
            "icon": "mdi:view-dashboard",
        }
        components["brightness"] = {
            "platform": "sensor",
            "name": "Brightness",
            "unique_id": f"{unique}_brightness",
            "state_topic": f"{prefix}/brightness",
            "unit_of_measurement": "%",
        }
    return {
        "device": {
            "identifiers": [unique],
            "name": f"PixelHub {settings.instance}",
            "manufacturer": "PixelHub",
            "model": "Information display",
            "sw_version": __version__,
        },
        "origin": {"name": "PixelHub", "sw_version": __version__, "support_url": PROJECT_URL},
        "availability": [{"topic": f"{prefix}/status"}],
        "components": components,
        "qos": 1,
    }


def discovery_topic(settings: MqttSettings) -> str:
    return f"{settings.discovery_prefix}/device/pixelhub_{settings.instance}/config"


class StateBridge:
    def __init__(self, client: MqttClient, server_id: str) -> None:
        self._client = client
        self._server_id = server_id
        self._settings: MqttSettings | None = None
        self._port: DisplayPort | None = None
        self._watches: list[Watch] = []
        self._bucket = TokenBucket(COMMAND_RATE, COMMAND_BURST)
        self._published: DisplayInfo | None = None
        self._discovery_topic: str | None = None
        self.rejected = 0
        """Commands refused (invalid or over the rate limit)."""
        client.on_connected.append(self._connected)

    def configure(self, settings: MqttSettings, port: DisplayPort | None) -> None:
        old = self._settings
        self._settings = settings
        self._port = port
        for watch in self._watches:
            watch.close()
        self._watches = []
        withdrawn = not settings.ha_discovery or discovery_topic(settings) != self._discovery_topic
        if old is not None and old.ha_discovery and self._discovery_topic is not None and withdrawn:
            self._client.publish(self._discovery_topic, b"", retain=True, qos=1)
            self._discovery_topic = None
        if not settings.enabled or not settings.publish_state or port is None:
            return
        prefix = settings.state_prefix
        if settings.accept_commands:
            for topic, handler in (
                (f"{prefix}/set/app", self._set_app),
                (f"{prefix}/set/brightness", self._set_brightness),
                (f"{prefix}/set/event", self._set_event),
                (f"{prefix}/set/action", self._set_action),
                (f"{prefix}/notify", self._notify),
            ):
                self._watches.append(self._client.watch(topic, handler, replay=False))
        if settings.ha_discovery:
            self._watches.append(
                self._client.watch(
                    f"{settings.discovery_prefix}/status", self._ha_status, replay=False
                )
            )
        self._published = None
        if self._client.connected:
            self._connected()

    # -- outgoing ------------------------------------------------------------------------

    def _active(self) -> tuple[MqttSettings, DisplayPort] | None:
        settings, port = self._settings, self._port
        if settings is None or port is None or not settings.enabled or not settings.publish_state:
            return None
        return settings, port

    def _connected(self) -> None:
        active = self._active()
        if active is None:
            return
        settings, _ = active
        self._client.publish(f"{settings.state_prefix}/status", b"online", retain=True, qos=1)
        self._published = None
        self.display_changed()
        if settings.ha_discovery:
            self._discover()

    def display_changed(self) -> None:
        """Publish the app and brightness if they changed (cheap; call on every change)."""
        active = self._active()
        if active is None or not self._client.connected:
            return
        settings, port = active
        info = port.info()
        previous, self._published = self._published, info
        prefix = settings.state_prefix
        if previous is None or previous.app != info.app:
            self._client.publish(f"{prefix}/app", info.app, retain=True, qos=1)
        if previous is None or previous.brightness != info.brightness:
            self._client.publish(f"{prefix}/brightness", str(info.brightness), retain=True, qos=1)
        if settings.ha_discovery and previous is not None and previous.apps != info.apps:
            self._discover()

    def event_raised(self, event: AppEvent, outcome: str) -> None:
        active = self._active()
        if active is None or not active[0].publish_events:
            return
        payload = {**event.model_dump(mode="json"), "outcome": outcome}
        self._client.publish(f"{active[0].state_prefix}/event", json.dumps(payload))

    def _discover(self) -> None:
        active = self._active()
        if active is None:
            return
        settings, port = active
        payload = discovery_payload(settings, self._server_id, port.info())
        self._discovery_topic = discovery_topic(settings)
        self._client.publish(self._discovery_topic, json.dumps(payload), retain=True, qos=1)

    def _ha_status(self, message: Message) -> None:
        if message.value == "online":
            self._discover()

    # -- commands ------------------------------------------------------------------------

    def _allow(self, message: Message) -> DisplayPort | None:
        active = self._active()
        if active is None or not active[0].accept_commands:
            return None
        if message.retained:  # a stale retained command must not replay on every connect
            self.rejected += 1
            return None
        if not self._bucket.take():
            self.rejected += 1
            log.warning("MQTT command on %s refused: rate limit", message.topic)
            return None
        return active[1]

    def _set_app(self, message: Message) -> None:
        port = self._allow(message)
        if port is None:
            return
        app = message.value if isinstance(message.value, str) else None
        if app is None or app not in port.info().apps:
            self.rejected += 1
            log.warning("MQTT command: no enabled app %r", message.value)
            return
        port.spawn(port.show(app))

    def _set_brightness(self, message: Message) -> None:
        port = self._allow(message)
        if port is None:
            return
        value = message.value
        if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 100:  # noqa: PLR2004
            self.rejected += 1
            log.warning("MQTT command: brightness must be 0-100, not %r", value)
            return
        port.spawn(port.set_brightness(round(value)))

    def _set_event(self, message: Message) -> None:
        port = self._allow(message)
        if port is None:
            return
        if not isinstance(message.value, dict):
            self.rejected += 1
            return
        try:
            event = AppEvent.model_validate({**message.value, "source": SOURCE})
        except ValidationError as exc:
            self.rejected += 1
            log.warning("MQTT command: invalid event: %s", exc)
            return
        port.raise_event(event)

    def _set_action(self, message: Message) -> None:
        port = self._allow(message)
        if port is None or port.run_action is None:
            return
        value = message.value if isinstance(message.value, str) else ""
        app, _, action = value.strip().partition("/")
        if not app or not action or app not in port.info().apps:
            self.rejected += 1
            log.warning("MQTT command: set/action wants <enabled app>/<action>, not %r", value)
            return
        port.spawn(port.run_action(app, action))

    def _notify(self, message: Message) -> None:
        port = self._allow(message)
        if port is None:
            return
        text = message.value if isinstance(message.value, str) else json.dumps(message.value)
        try:
            event = AppEvent(source=SOURCE, kind="notify", title=text.strip()[:48] or "Message")
        except ValidationError:
            self.rejected += 1
            return
        port.raise_event(event)
