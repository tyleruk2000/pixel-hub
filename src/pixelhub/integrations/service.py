"""``Integrations``: owns the MQTT client, the bundled broker, Home Assistant and the
custom sources; stores their settings; resolves apps' ``SourceRef``s to providers.

The hub creates one, starts it with the service and stops it on shutdown. Every
change is validated by the settings models, written to the store, then applied
live: the client reconnects, the broker restarts, and apps using sources restart
(they resolve their sources in ``start()``).
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import BaseModel, JsonValue, ValidationError

from pixelhub.integrations.custom.files import SOURCES_DIR, LocalFile
from pixelhub.integrations.custom.http import HttpJson, resolve_headers
from pixelhub.integrations.custom.push import PushFeed, PushIn, normalise
from pixelhub.integrations.custom.rss import RssFeed
from pixelhub.integrations.custom.webhooks import (
    Delivery,
    Outcome,
    WebhookFeed,
    WebhookStore,
    new_token,
)
from pixelhub.integrations.homeassistant.service import HaEntity, HomeAssistant
from pixelhub.integrations.mqtt.bridge import DisplayPort, StateBridge
from pixelhub.integrations.mqtt.broker import BundledBroker, new_password
from pixelhub.integrations.mqtt.client import Endpoint, MqttClient, ProbeResult, probe
from pixelhub.integrations.mqtt.provider import MqttTopic
from pixelhub.integrations.mqtt.topics import Message
from pixelhub.integrations.settings import (
    BROKER_PASSWORD,
    HA_TOKEN,
    MQTT_PASSWORD,
    AnySource,
    CustomSources,
    HomeAssistantSettings,
    HttpSource,
    MqttSettings,
    PushSource,
    RssSource,
    TokenSource,
    WebhookSource,
)
from pixelhub.providers.manager import describe_error
from pixelhub.sdk.events import AppEvent
from pixelhub.sdk.extract import compile_expression, display_text
from pixelhub.sdk.sources import CustomSourceRef, HomeAssistantRef, MqttRef

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from pathlib import Path

    from pixelhub.providers import Provider
    from pixelhub.sdk.sources import SourceRef
    from pixelhub.sdk.storage import AppStorage
    from pixelhub.store import Store

log = logging.getLogger(__name__)

M = TypeVar("M", bound=BaseModel)

INSPECTOR_IDLE = timedelta(minutes=2)
INSPECTOR_LIMIT = 50
VICTRON_KEEPALIVE_S = 30.0
PEEK_CACHE_S = 30.0
PEEK_TIMEOUT = 15.0


def load(stored: dict[str, Any], key: str, model: type[M]) -> M:
    raw = stored.get(key)
    if raw is None:
        return model()
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        log.warning("stored %s settings are invalid, using defaults: %s", key, exc)
        return model()


@dataclass
class _Inspector:
    pattern: str
    watch: Any
    expires: datetime
    messages: list[Message] = field(default_factory=list)


class Integrations:
    def __init__(
        self,
        *,
        store: Store,
        now: Callable[[], datetime],
        data_dir: Path,
        server_id: str,
        emit: Callable[[AppEvent], None],
        sources_changed: Callable[[], Awaitable[None]],
        webhook_storage: AppStorage | None = None,
    ) -> None:
        self._store = store
        self._now = now
        self._data_dir = data_dir
        self._server_id = server_id
        self._emit = emit
        self._sources_changed = sources_changed
        stored = store.settings()
        self.mqtt_settings = load(stored, "mqtt", MqttSettings)
        self.ha_settings = load(stored, "homeassistant", HomeAssistantSettings)
        self.custom = load(stored, "custom_sources", CustomSources)
        self.mqtt = MqttClient(now=now)
        self.bridge = StateBridge(self.mqtt, server_id)
        self._display: DisplayPort | None = None
        self.broker = BundledBroker(lambda: store.secret(BROKER_PASSWORD))
        self.webhooks = WebhookStore(now, webhook_storage)
        self.webhooks.on_delivery = self._webhook_event
        self.homeassistant = HomeAssistant(now=now)
        self._inspector: _Inspector | None = None
        self._peeks: dict[object, tuple[datetime, Peek]] = {}
        self._keepalive: asyncio.Task[None] | None = None

    # -- lifecycle -----------------------------------------------------------------------

    def attach_display(self, port: DisplayPort) -> None:
        """How the state bridge reads and controls the main display (set by the hub)."""
        self._display = port

    async def start(self) -> None:
        self.webhooks.configure(self._hooks())
        await self._apply_mqtt()
        await self.homeassistant.configure(self._ha_connection())

    async def stop(self) -> None:
        await self._stop_keepalive()
        self.close_inspector()
        await self.homeassistant.configure(None)
        await self.mqtt.stop(final=self._offline())
        await self.broker.stop()

    # -- settings ------------------------------------------------------------------------

    async def _put(self, key: str, value: BaseModel) -> None:
        await asyncio.to_thread(self._store.put_setting, key, value.model_dump(mode="json"))

    async def set_mqtt(self, settings: MqttSettings) -> None:
        if settings.broker.enabled and self._store.secret(BROKER_PASSWORD) is None:
            await asyncio.to_thread(
                self._store.put_secret, BROKER_PASSWORD, new_password(), self._now()
            )
        await self._put("mqtt", settings)
        self.mqtt_settings = settings
        await self._apply_mqtt()
        await self._sources_changed()

    async def set_homeassistant(self, settings: HomeAssistantSettings) -> None:
        await self._put("homeassistant", settings)
        self.ha_settings = settings
        await self.homeassistant.configure(self._ha_connection())
        await self._sources_changed()

    async def set_custom(self, sources: CustomSources) -> dict[str, str]:
        """Replace the custom sources. Webhook token hashes are kept from the stored
        sources (the UI never sees them); a new webhook or push key gets a token, returned
        once."""
        tokens: dict[str, str] = {}
        kept: list[AnySource] = []
        for source in sources.sources:
            if isinstance(source, TokenSource):
                old = self.custom.get(source.id)
                if isinstance(old, TokenSource) and old.kind == source.kind and old.token_hash:
                    source = source.model_copy(update={"token_hash": old.token_hash})  # noqa: PLW2901
                else:
                    token, digest = new_token()
                    tokens[source.id] = token
                    source = source.model_copy(update={"token_hash": digest})  # noqa: PLW2901
            kept.append(source)
        stored = CustomSources(sources=tuple(kept))
        await self._put("custom_sources", stored)
        self.custom = stored
        self.webhooks.configure(self._hooks())
        await self._sources_changed()
        return tokens

    # -- backup and restore --------------------------------------------------------------

    def for_backup(self) -> tuple[MqttSettings, HomeAssistantSettings, CustomSources]:
        """The settings as a backup holds them: webhook token hashes left out."""
        scrubbed = tuple(
            s.model_copy(update={"token_hash": ""}) if isinstance(s, TokenSource) else s
            for s in self.custom.sources
        )
        return self.mqtt_settings, self.ha_settings, CustomSources(sources=scrubbed)

    def restorable(self, custom: CustomSources) -> tuple[CustomSources, list[str]]:
        """Restored custom sources keeping the token of webhooks that exist here, with a
        note for each webhook that needs a new token."""
        kept: list[AnySource] = []
        notes: list[str] = []
        for source in custom.sources:
            if isinstance(source, TokenSource):
                old = self.custom.get(source.id)
                same = isinstance(old, TokenSource) and old.kind == source.kind
                digest = old.token_hash if same and isinstance(old, TokenSource) else ""
                source = source.model_copy(update={"token_hash": digest})  # noqa: PLW2901
                if not digest:
                    what = "Push key" if isinstance(source, PushSource) else "Webhook"
                    notes.append(f"{what} {source.name!r} needs a new token (Settings > Sources)")
            kept.append(source)
        return CustomSources(sources=tuple(kept)), notes

    def missing_credentials(
        self,
        mqtt: MqttSettings | None,
        ha: HomeAssistantSettings | None,
        custom: CustomSources | None,
    ) -> list[str]:
        """Credentials restored settings rely on that are not stored here."""
        needed: dict[str, str] = {}
        if mqtt is not None and mqtt.enabled and mqtt.username and not mqtt.use_bundled_broker:
            needed[MQTT_PASSWORD] = "MQTT broker password"
        if ha is not None and ha.enabled:
            needed[HA_TOKEN] = "Home Assistant token"
        for source in custom.sources if custom is not None else ():
            for header in getattr(source, "headers", ()):
                if header.secret:
                    needed[header.secret] = f"credential {header.secret!r} for {source.name!r}"
        stored = {s.name for s in self._store.secrets()}
        return [f"Set the {label} again" for name, label in needed.items() if name not in stored]

    async def apply_restored(
        self,
        mqtt: MqttSettings | None,
        ha: HomeAssistantSettings | None,
        custom: CustomSources | None,
    ) -> None:
        """Apply settings a restore has already written."""
        if mqtt is not None:
            if mqtt.broker.enabled and self._store.secret(BROKER_PASSWORD) is None:
                await asyncio.to_thread(
                    self._store.put_secret, BROKER_PASSWORD, new_password(), self._now()
                )
            self.mqtt_settings = mqtt
            await self._apply_mqtt()
        if ha is not None:
            self.ha_settings = ha
            await self.homeassistant.configure(self._ha_connection())
        if custom is not None:
            self.custom = custom
            self.webhooks.configure(self._hooks())
        if mqtt is not None or ha is not None or custom is not None:
            await self._sources_changed()

    async def new_webhook_token(self, hook_id: str) -> str:
        source = self.custom.get(hook_id)
        if not isinstance(source, TokenSource):
            raise LookupError(f"no webhook or push key {hook_id!r}")  # noqa: TRY004 - a lookup
        token, digest = new_token()
        updated = tuple(
            s.model_copy(update={"token_hash": digest}) if s.id == hook_id else s
            for s in self.custom.sources
        )
        self.custom = CustomSources(sources=updated)
        await self._put("custom_sources", self.custom)
        self.webhooks.configure(self._hooks())
        return token

    async def secrets_changed(self) -> None:
        """A credential changed: passwords and tokens are read when connecting."""
        await self._apply_mqtt()
        await self.homeassistant.configure(self._ha_connection())

    def _hooks(self) -> list[TokenSource]:
        return [s for s in self.custom.sources if isinstance(s, TokenSource)]

    # -- MQTT ----------------------------------------------------------------------------

    def endpoint(self, settings: MqttSettings | None = None) -> Endpoint | None:
        settings = settings or self.mqtt_settings
        if not settings.enabled:
            return None
        will = (f"{settings.state_prefix}/status", b"offline") if settings.publish_state else None
        client_id = settings.client_id or f"pixelhub-{settings.instance}-{self._server_id[-6:]}"
        if settings.use_bundled_broker:
            broker = settings.broker
            return Endpoint(
                host="127.0.0.1" if broker.host in ("0.0.0.0", "127.0.0.1") else broker.host,  # noqa: S104
                port=broker.port,
                client_id=client_id,
                username=broker.username,
                password=self._store.secret(BROKER_PASSWORD),
                keepalive_s=settings.keepalive_s,
                will=will,
            )
        return Endpoint(
            host=settings.host,
            port=settings.port,
            client_id=client_id,
            username=settings.username,
            password=self._store.secret(MQTT_PASSWORD),
            tls=settings.tls,
            tls_insecure=settings.tls_insecure,
            ca_certificate=settings.ca_certificate,
            keepalive_s=settings.keepalive_s,
            will=will,
        )

    def _offline(self) -> tuple[str, bytes] | None:
        settings = self.mqtt_settings
        return (f"{settings.state_prefix}/status", b"offline") if settings.publish_state else None

    async def _apply_mqtt(self) -> None:
        settings = self.mqtt_settings
        await self.broker.apply(settings.broker)
        endpoint = self.endpoint()
        if endpoint != self.mqtt.endpoint:
            await self.mqtt.stop(final=self._offline() if endpoint is None else None)
            await self.mqtt.configure(endpoint)
        self.bridge.configure(settings, self._display)
        await self._stop_keepalive()
        if settings.enabled and settings.victron_portal_id:
            self._keepalive = asyncio.create_task(
                self._victron_keepalive(settings.victron_portal_id), name="pixelhub-victron"
            )

    async def test_mqtt(self, settings: MqttSettings, password: str | None) -> ProbeResult:
        """Try ``settings`` once; ``password`` (if given) instead of the stored one."""
        if settings.use_bundled_broker and not self.broker.running:
            return ProbeResult(ok=False, message="the bundled broker is not running", elapsed_ms=0)
        endpoint = self.endpoint(settings.model_copy(update={"enabled": True}))
        if endpoint is None:
            return ProbeResult(ok=False, message="nothing to connect to", elapsed_ms=0)
        # Its own client id: reusing the live one would make the broker drop that session.
        endpoint = dataclasses.replace(endpoint, client_id=f"{endpoint.client_id}-test", will=None)
        if password is not None and not settings.use_bundled_broker:
            endpoint = dataclasses.replace(endpoint, password=password)
        return await probe(endpoint)

    async def _victron_keepalive(self, portal_id: str) -> None:
        """Venus OS stops publishing 60 s after the last keepalive. The first one after a
        connect asks for a full republish; later ones suppress it."""
        topic = f"R/{portal_id}/keepalive"
        full = True
        while True:
            if self.mqtt.connected:
                payload = "" if full else json.dumps({"keepalive-options": ["suppress-republish"]})
                full = not self.mqtt.publish(topic, payload)
                await asyncio.sleep(VICTRON_KEEPALIVE_S)
            else:
                full = True
                await self.mqtt.changed()

    async def _stop_keepalive(self) -> None:
        task, self._keepalive = self._keepalive, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    # -- topic inspector -----------------------------------------------------------------

    def inspect(self, pattern: str) -> None:
        """Watch ``pattern`` (wildcards allowed) for the inspector; replaces any previous."""
        self.close_inspector()
        inspector = _Inspector(pattern, None, self._now() + INSPECTOR_IDLE)
        inspector.messages = self.mqtt.recent(pattern, INSPECTOR_LIMIT)

        def seen(message: Message) -> None:
            if self._now() > inspector.expires:
                self.close_inspector()
                return
            inspector.messages = [
                message,
                *(m for m in inspector.messages if m.topic != message.topic),
            ][:INSPECTOR_LIMIT]

        inspector.watch = self.mqtt.watch(pattern, seen, replay=False)
        self._inspector = inspector

    def inspector_messages(self) -> tuple[str | None, list[Message]]:
        inspector = self._inspector
        if inspector is None:
            return None, []
        inspector.expires = self._now() + INSPECTOR_IDLE
        return inspector.pattern, list(inspector.messages)

    def close_inspector(self) -> None:
        inspector, self._inspector = self._inspector, None
        if inspector is not None and inspector.watch is not None:
            inspector.watch.close()

    # -- Home Assistant ------------------------------------------------------------------

    def _ha_connection(self) -> tuple[HomeAssistantSettings, str] | None:
        settings = self.ha_settings
        token = self._store.secret(HA_TOKEN)
        if not settings.enabled or not token:
            return None
        return settings, token

    # -- webhooks ------------------------------------------------------------------------

    def deliver(self, hook_id: str, token: str | None, body: bytes, content_type: str) -> Outcome:
        if not isinstance(self.custom.get(hook_id), WebhookSource):
            return Outcome.UNKNOWN
        return self.webhooks.deliver(hook_id, token, body, content_type)

    def push_key(self, token: str | None) -> PushSource | None:
        """The push key a token belongs to (for ``/api/notify`` and ``/api/goto``)."""
        owner = self.webhooks.owner(token)
        return owner if isinstance(owner, PushSource) else None

    def push(self, key_id: str, token: str | None, push: PushIn, size: int) -> Outcome:
        """Store an already validated push for ``key_id`` (token and rate limit checked)."""
        if not isinstance(self.custom.get(key_id), PushSource):
            return Outcome.UNKNOWN
        checked = self.webhooks.admit(key_id, token)
        if checked is Outcome.ACCEPTED:
            self.webhooks.store(key_id, normalise(push, self._now()), size)
        return checked

    def _webhook_event(self, hook: TokenSource, delivery: Delivery) -> None:
        if not isinstance(hook, WebhookSource) or not hook.raise_event:
            return
        title = hook.name
        if hook.event_title:
            text = display_text(compile_expression(hook.event_title).apply(delivery.value))
            title = text or hook.name
        try:
            self._emit(
                AppEvent(
                    source="webhook",
                    kind=f"hook.{hook.id}",
                    title=title[:48],
                    dedupe_key=f"webhook:{hook.id}",
                )
            )
        except ValidationError:
            log.warning("webhook %s: the event was not valid", hook.id)

    # -- resolving sources for apps ------------------------------------------------------

    def resolve(self, ref: SourceRef) -> Provider[JsonValue]:
        """The provider behind ``ref``; ``LookupError`` for an unknown custom source."""
        if isinstance(ref, MqttRef):
            stale = timedelta(seconds=self.mqtt_settings.stale_after_s)
            return MqttTopic(self.mqtt, ref.topic, stale)
        if isinstance(ref, HomeAssistantRef):
            return HaEntity(self.homeassistant, ref.entity_id)
        assert isinstance(ref, CustomSourceRef)  # noqa: S101 - the union is closed
        source = self.custom.get(ref.source)
        if source is None:
            raise LookupError(f"no custom source {ref.source!r}")
        return self.custom_provider(source)

    def custom_provider(self, source: AnySource) -> Provider[JsonValue]:
        if isinstance(source, HttpSource):
            return HttpJson(source, resolve_headers(source, self._store.secret))
        if isinstance(source, RssSource):
            return RssFeed(source)
        if isinstance(source, WebhookSource):
            return WebhookFeed(self.webhooks, source)
        if isinstance(source, PushSource):
            return PushFeed(self.webhooks, source)
        return LocalFile(source, self._data_dir / SOURCES_DIR)

    # -- previews for the editors --------------------------------------------------------

    async def peek(self, ref: SourceRef) -> Peek:
        """The current value behind ``ref`` without subscribing an app: the MQTT cache,
        the Home Assistant state, a webhook's last delivery, or one fetch (cached
        ``PEEK_CACHE_S``) of an HTTP, RSS or file source."""
        if isinstance(ref, MqttRef):
            if not self.mqtt_settings.enabled:
                return Peek(error="MQTT is off")
            recent = self.mqtt.recent(ref.topic, 1)
            if not recent:
                return Peek(error="nothing received on this topic yet")
            return Peek(recent[0].value, recent[0].received_at)
        if isinstance(ref, HomeAssistantRef):
            try:
                state = await self.homeassistant.state(ref.entity_id)
            except ConnectionError as exc:
                return Peek(error=str(exc))
            return Peek(state, self._now()) if state is not None else Peek(error="unknown entity")
        return await self._peek_custom(ref.source)

    async def _peek_custom(self, source_id: str) -> Peek:
        source = self.custom.get(source_id)
        if source is None:
            return Peek(error=f"no custom source {source_id!r}")
        if isinstance(source, TokenSource):
            delivery = self.webhooks.latest(source.id)
            if delivery is None:
                return Peek(error="nothing delivered yet")
            return Peek(delivery.value, delivery.received_at)
        cached = self._peeks.get(source)
        if cached is not None and (self._now() - cached[0]).total_seconds() < PEEK_CACHE_S:
            return cached[1]
        provider = self.custom_provider(source)
        try:
            async with asyncio.timeout(PEEK_TIMEOUT):
                value = await provider.fetch(_NO_CLIENT)
        except Exception as exc:  # noqa: BLE001 - shown in the editor
            result = Peek(error=describe_error(exc))
        else:
            result = Peek(value, self._now())
        self._peeks = {k: v for k, v in self._peeks.items() if k in self.custom.sources}
        self._peeks[source] = (self._now(), result)
        return result


@dataclass(frozen=True, slots=True)
class Peek:
    value: JsonValue = None
    at: datetime | None = None
    error: str | None = None


class _NoClient:
    """Custom providers fetch with their own guarded client, never the shared one."""


_NO_CLIENT: Any = _NoClient()
