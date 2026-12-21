"""MQTT, the bundled broker, Home Assistant and custom sources (Settings in the web UI).

Every route needs a session and passes the CSRF guard. Passwords and tokens are
write-only: they go to the credential store and come back only as "set" flags,
except a freshly generated broker password or webhook token, shown once.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from pixelhub.api.deps import HubDep, csrf_guard, require_session
from pixelhub.apps.tiles_presets import Preset, presets
from pixelhub.core.hub import Hub
from pixelhub.integrations.custom.webhooks import WebhookStore
from pixelhub.integrations.homeassistant.service import EntityInfo, HaStatus
from pixelhub.integrations.mqtt import broker_available, client_available
from pixelhub.integrations.mqtt.broker import BrokerStatus, new_password
from pixelhub.integrations.mqtt.client import MqttStatus
from pixelhub.integrations.settings import (
    BROKER_PASSWORD,
    HA_TOKEN,
    MQTT_PASSWORD,
    CustomSources,
    HomeAssistantSettings,
    MqttSettings,
    TokenSource,
)
from pixelhub.sdk.extract import ExtractError, compile_expression, display_text
from pixelhub.sdk.sources import SOURCE_ID_PATTERN, SourceRef, check_topic

router = APIRouter(
    prefix="/api/integrations",
    tags=["integrations"],
    dependencies=[Depends(require_session), Depends(csrf_guard)],
)

SourceId = Annotated[str, Path(pattern=SOURCE_ID_PATTERN)]
PREVIEW_CHARS = 2000


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# -- MQTT ------------------------------------------------------------------------------


class MqttOut(BaseModel):
    settings: MqttSettings
    status: MqttStatus
    broker: BrokerStatus
    client_installed: bool
    broker_installed: bool
    password_set: bool
    broker_password_set: bool


class MqttTestIn(_In):
    settings: MqttSettings
    password: str | None = Field(default=None, max_length=256, description="Else the stored one")


class TestOut(BaseModel):
    ok: bool
    message: str
    elapsed_ms: int | None = None


class BrokerPasswordIn(_In):
    password: str | None = Field(
        default=None, min_length=8, max_length=128, description="Empty: generate one"
    )


class BrokerPasswordOut(BaseModel):
    username: str
    password: str
    """Shown once; it is stored as a credential."""


class InspectorIn(_In):
    pattern: str = Field(max_length=256)

    @field_validator("pattern")
    @classmethod
    def _pattern(cls, value: str) -> str:
        return check_topic(value, wildcards=True)


class InspectedMessage(BaseModel):
    topic: str
    payload: str
    size: int
    retained: bool
    received_at: datetime


class InspectorOut(BaseModel):
    pattern: str | None
    messages: list[InspectedMessage]


def mqtt_out(hub: Hub) -> MqttOut:
    integrations = hub.integrations
    return MqttOut(
        settings=integrations.mqtt_settings,
        status=integrations.mqtt.status(),
        broker=integrations.broker.status(),
        client_installed=client_available(),
        broker_installed=broker_available(),
        password_set=hub.store.secret(MQTT_PASSWORD) is not None,
        broker_password_set=hub.store.secret(BROKER_PASSWORD) is not None,
    )


@router.get("/mqtt")
def get_mqtt(hub: HubDep) -> MqttOut:
    return mqtt_out(hub)


@router.put("/mqtt")
async def put_mqtt(body: MqttSettings, hub: HubDep) -> MqttOut:
    """Saved and applied live: the client reconnects, the broker (re)starts or stops."""
    await hub.integrations.set_mqtt(body)
    hub.events.emit("settings.changed", "MQTT settings saved")
    return mqtt_out(hub)


@router.post("/mqtt/test")
async def test_mqtt(body: MqttTestIn, hub: HubDep) -> TestOut:
    """Connect once with these settings (not saved) and report the result."""
    result = await hub.integrations.test_mqtt(body.settings, body.password)
    return TestOut(ok=result.ok, message=result.message, elapsed_ms=result.elapsed_ms)


@router.post("/mqtt/broker/password")
async def broker_password(body: BrokerPasswordIn, hub: HubDep) -> BrokerPasswordOut:
    """Set (or generate) the bundled broker's password; the broker restarts with it."""
    password = body.password or new_password()
    await asyncio.to_thread(hub.store.put_secret, BROKER_PASSWORD, password, hub.clock.now())
    await hub.integrations.secrets_changed()
    hub.events.emit("settings.changed", "Bundled MQTT broker password changed")
    return BrokerPasswordOut(
        username=hub.integrations.mqtt_settings.broker.username, password=password
    )


def _inspector(hub: Hub) -> InspectorOut:
    pattern, messages = hub.integrations.inspector_messages()
    return InspectorOut(
        pattern=pattern,
        messages=[
            InspectedMessage(
                topic=m.topic,
                payload=m.preview(),
                size=m.size,
                retained=m.retained,
                received_at=m.received_at,
            )
            for m in messages
        ],
    )


@router.put("/mqtt/inspector")
def start_inspector(body: InspectorIn, hub: HubDep) -> InspectorOut:
    """Watch a topic pattern for two minutes after the last read (at most 50 topics)."""
    if not hub.integrations.mqtt.connected:
        raise HTTPException(status.HTTP_409_CONFLICT, "MQTT is not connected")
    hub.integrations.inspect(body.pattern)
    return _inspector(hub)


@router.get("/mqtt/inspector")
def read_inspector(hub: HubDep) -> InspectorOut:
    return _inspector(hub)


@router.delete("/mqtt/inspector", status_code=status.HTTP_204_NO_CONTENT)
def stop_inspector(hub: HubDep) -> None:
    hub.integrations.close_inspector()


# -- Home Assistant --------------------------------------------------------------------


class HomeAssistantOut(BaseModel):
    settings: HomeAssistantSettings
    status: HaStatus
    token_set: bool


class HaTestIn(_In):
    settings: HomeAssistantSettings
    token: str | None = Field(default=None, max_length=1024, description="Else the stored one")


def ha_out(hub: Hub) -> HomeAssistantOut:
    return HomeAssistantOut(
        settings=hub.integrations.ha_settings,
        status=hub.integrations.homeassistant.status(),
        token_set=hub.store.secret(HA_TOKEN) is not None,
    )


@router.get("/homeassistant")
def get_homeassistant(hub: HubDep) -> HomeAssistantOut:
    return ha_out(hub)


@router.put("/homeassistant")
async def put_homeassistant(body: HomeAssistantSettings, hub: HubDep) -> HomeAssistantOut:
    await hub.integrations.set_homeassistant(body)
    hub.events.emit("settings.changed", "Home Assistant settings saved")
    return ha_out(hub)


@router.post("/homeassistant/test")
async def test_homeassistant(body: HaTestIn, hub: HubDep) -> TestOut:
    token = body.token or hub.store.secret(HA_TOKEN)
    if not body.settings.url:
        return TestOut(ok=False, message="give the Home Assistant URL")
    if not token:
        return TestOut(ok=False, message="store a long-lived access token first")
    result = await hub.integrations.homeassistant.test(body.settings, token)
    return TestOut(ok=result.ok, message=result.message)


@router.get("/homeassistant/entities")
async def ha_entities(
    hub: HubDep, q: Annotated[str, Query(max_length=64)] = ""
) -> list[EntityInfo]:
    """Entities for the picker (id, friendly name, state, unit), at most 50."""
    try:
        return await hub.integrations.homeassistant.entities(q)
    except Exception as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Home Assistant: {exc}") from exc


# -- custom sources --------------------------------------------------------------------


class SourceStateOut(BaseModel):
    id: str
    kind: str
    webhook_path: str | None
    """For webhooks and push keys: where to POST (add the token)."""
    last_delivery: datetime | None


class SourcesOut(BaseModel):
    sources: CustomSources
    states: list[SourceStateOut]
    new_tokens: dict[str, str] = Field(
        default_factory=dict, description="Webhook tokens created by this request, shown once"
    )


class TokenOut(BaseModel):
    token: str
    webhook_path: str


def _path(source_id: str, kind: str) -> str | None:
    return {"webhook": f"/api/hooks/{source_id}", "push": f"/api/push/{source_id}"}.get(kind)


def _state(hooks: WebhookStore, source_id: str, kind: str) -> SourceStateOut:
    path = _path(source_id, kind)
    latest = hooks.latest(source_id) if path else None
    return SourceStateOut(
        id=source_id,
        kind=kind,
        webhook_path=path,
        last_delivery=latest.received_at if latest else None,
    )


def sources_out(hub: Hub, tokens: dict[str, str] | None = None) -> SourcesOut:
    custom = hub.integrations.custom
    redacted = CustomSources(
        sources=tuple(
            s.model_copy(update={"token_hash": ""}) if isinstance(s, TokenSource) else s
            for s in custom.sources
        )
    )
    return SourcesOut(
        sources=redacted,
        states=[_state(hub.integrations.webhooks, s.id, s.kind) for s in custom.sources],
        new_tokens=tokens or {},
    )


@router.get("/sources")
def get_sources(hub: HubDep) -> SourcesOut:
    return sources_out(hub)


@router.put("/sources")
async def put_sources(body: CustomSources, hub: HubDep) -> SourcesOut:
    """Replace every custom source. New webhooks get a token, returned once."""
    tokens = await hub.integrations.set_custom(body)
    hub.events.emit("settings.changed", f"Custom sources saved ({len(body.sources)})")
    return sources_out(hub, tokens)


@router.post("/sources/{source_id}/token")
async def new_token(source_id: SourceId, hub: HubDep) -> TokenOut:
    """A new webhook or push-key token; the old one stops working at once."""
    try:
        token = await hub.integrations.new_webhook_token(source_id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    source = hub.integrations.custom.get(source_id)
    kind = source.kind if source is not None else "webhook"
    return TokenOut(token=token, webhook_path=_path(source_id, kind) or "")


# -- tile presets ------------------------------------------------------------------------


@router.get("/presets")
def tile_presets(hub: HubDep) -> list[Preset]:
    """Pages the tile editor can start from (Victron topics use the stored portal id)."""
    return presets(hub.integrations.mqtt_settings.victron_portal_id)


# -- previews ----------------------------------------------------------------------------


class PreviewIn(_In):
    source: SourceRef
    expression: str = Field(default="", max_length=256)


class PreviewOut(BaseModel):
    ok: bool
    text: str | None
    """The expression's result as it would be drawn; None draws ``--``."""
    value: JsonValue = None
    """The result itself (numbers stay numbers)."""
    raw: str | None
    """The source's whole value, as JSON, truncated."""
    received_at: datetime | None
    error: str | None
    kind: Literal["number", "text", "boolean", "list", "object", "missing"]


def _kind(value: object) -> Literal["number", "text", "boolean", "list", "object", "missing"]:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int | float):
        return "number"
    if isinstance(value, str):
        return "text"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "object"
    return "missing"


@router.post("/preview")
async def preview(body: PreviewIn, hub: HubDep) -> PreviewOut:
    """Apply ``expression`` to the source's current value, for the tile editor."""
    try:
        extractor = compile_expression(body.expression)
    except ExtractError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            [{"loc": ["body", "expression"], "msg": str(exc), "type": "expression"}],
        ) from exc
    peek = await hub.integrations.peek(body.source)
    if peek.error is not None:
        return PreviewOut(
            ok=False, text=None, raw=None, received_at=None, error=peek.error, kind="missing"
        )
    result = extractor.apply(peek.value, tz=hub.timezone())
    raw = json.dumps(peek.value, ensure_ascii=False)
    plain: JsonValue = (
        None if not isinstance(result, str | int | float | bool | list | dict) else result
    )
    return PreviewOut(
        ok=True,
        text=display_text(result),
        value=plain,
        raw=raw if len(raw) <= PREVIEW_CHARS else raw[:PREVIEW_CHARS] + "…",
        received_at=peek.at,
        error=None,
        kind=_kind(plain),
    )
