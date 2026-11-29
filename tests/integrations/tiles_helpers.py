"""Run apps that use ``ctx.subscribe_source`` with fixed data per source reference."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from pydantic import JsonValue

from pixelhub.integrations.simulated import SimulatedNumber
from pixelhub.providers import Provider, Snapshot
from pixelhub.sdk import AppEvent
from pixelhub.sdk.sources import (
    CUSTOM_HTTP,
    HOME_ASSISTANT,
    MQTT,
    CustomSourceRef,
    HomeAssistantRef,
    MqttRef,
    SourceRef,
)
from pixelhub.sdk.testing import AppTester, StaticSubscription


def ref_key(ref: SourceRef) -> str:
    if isinstance(ref, MqttRef):
        return f"mqtt:{ref.topic}"
    if isinstance(ref, HomeAssistantRef):
        return f"ha:{ref.entity_id}"
    assert isinstance(ref, CustomSourceRef)
    return f"custom:{ref.source}"


class FakeSource(Provider[JsonValue]):
    refresh_interval = timedelta(seconds=5)
    stale_after = timedelta(minutes=15)

    def __init__(self, ref: SourceRef) -> None:
        self.id = {"mqtt": MQTT, "homeassistant": HOME_ASSISTANT}.get(ref.kind, CUSTOM_HTTP)
        self.name = ref_key(ref)

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.name,)

    async def fetch(self, client: Any) -> JsonValue:
        raise NotImplementedError

    def simulated(self) -> SimulatedNumber:
        return SimulatedNumber(self.name)


@dataclass
class SourceTester(AppTester):
    """``data`` maps ``ref_key(ref)`` to a value, a ``Snapshot``, None or an Exception."""

    events: list[AppEvent] = field(default_factory=list)
    by_key: dict[str, StaticSubscription[Any]] = field(default_factory=dict)

    def _subscribe(
        self, provider: Provider[Any], on_change: Callable[[Snapshot[Any]], None] | None
    ) -> StaticSubscription[Any]:
        del on_change
        name = provider.name if isinstance(provider, FakeSource) else provider.id
        sub = StaticSubscription(provider, self.data.get(name), lambda: self.now)
        self.by_key[name] = sub
        return sub

    def context(self) -> Any:
        return dataclasses.replace(
            super().context(),
            _resolve_source=FakeSource,
            _emit_event=self.events.append,
            app_id=self.app.manifest.id,
        )

    def set(self, key: str, value: object, now: datetime | None = None) -> None:
        if now is not None:
            self.now = now
        self.by_key[key].set(value)


def data(values: Mapping[str, object]) -> dict[str, object]:
    return dict(values)
