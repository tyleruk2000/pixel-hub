"""Read-only examples for the display picker. No hub, plugin directory or live services."""

from __future__ import annotations

import asyncio
import dataclasses
import io
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any, TypeVar

from pixelhub.apps import BUILTIN_APPS
from pixelhub.devices.profiles import parse_profile, render_profile_for
from pixelhub.integrations.mqtt.client import MqttClient
from pixelhub.integrations.mqtt.provider import MqttTopic
from pixelhub.providers import Provider, Snapshot
from pixelhub.registry import build_registry
from pixelhub.sdk import AppContext, Location, Preferences
from pixelhub.sdk.sources import MqttRef, SourceRef
from pixelhub.sdk.testing import AppTester, StaticSubscription, snapshot

T = TypeVar("T")
_APPS = {app.manifest.id: app for app in BUILTIN_APPS}
_PROFILES = {"led-128x64", "led-64x32", "lcd-800x480", "amoled-240x536", "eink-792x272"}
_NOW = datetime(2026, 11, 29, 9, 17, 15, tzinfo=UTC)
_LONDON = Preferences(timezone=UTC, location=Location("London", 51.51, -0.13))

# Give otherwise empty apps a sample target or select their built-in demo.
SAMPLE_CONFIGS: dict[str, dict[str, Any]] = {
    "countdown": {"at_1": "2026-12-25"},
    "tiles": {
        "pages": [
            {
                "tiles": [
                    {
                        "label": "Battery",
                        "unit": "%",
                        "source": {"kind": "mqtt", "topic": "battery"},
                    }
                ]
            }
        ]
    },
    "feed": {"hacker_news": True},
    "ai_usage": {"simulate": True},
    "fitness": {"simulate": True},
    "mountains": {"simulate": True},
    "marine_radar": {"simulate": True},
    "household": {"shopping_list": "Milk, Bread, Apples, Tea"},
    "sports": {"simulate": True},
    "journey": {"simulate": True},
    "metar": {"stations": ["EGLL"]},
    "aprs": {"callsign": "N0CALL", "screens": ["stations"]},
    "meshtastic": {"screens": ["nodes"]},
    "energy": {"source": "simulated"},
    "airport_board": {"schedule_source": "aerodatabox-paid", "live_source": "off"},
    "uk_rail": {"stations": ["KGX"]},
}


class _Sample(AppTester):
    def _subscribe(
        self, provider: Provider[T], on_change: Callable[[Snapshot[T]], None] | None
    ) -> StaticSubscription[T]:
        sub = super()._subscribe(provider, on_change)
        value = provider.simulated().sample(self.now)
        sub.set(snapshot(value, self.now, simulated=True, stale_after=provider.stale_after))
        return sub

    def _topic(self, ref: SourceRef) -> MqttTopic:
        # Tiles uses a single sample topic. This client has no endpoint or listener.
        if not isinstance(ref, MqttRef):
            raise TypeError("Unsupported sample source")
        return MqttTopic(MqttClient(now=lambda: self.now), ref.topic, timedelta(minutes=15))

    def context(self) -> AppContext:
        return dataclasses.replace(
            super().context(),
            app_id=self.app.manifest.id,
            _resolve_source=self._topic,
            is_simulated=lambda _: True,
        )


async def _render(app_id: str, profile: str) -> bytes:
    registry = build_registry([_APPS[app_id]], configs=SAMPLE_CONFIGS)
    sample = _Sample(registry.get(app_id).plugin, _NOW, preferences=_LONDON)
    caps = parse_profile(profile).capabilities
    try:
        await sample.start()
        canvas = sample.render(
            *caps.native_size, profile=render_profile_for(caps), capabilities=caps
        )
        buf = io.BytesIO()
        canvas.image.save(buf, "PNG")
        return buf.getvalue()
    finally:
        await sample.stop()


@lru_cache(maxsize=32)
def sample_png(app_id: str, profile: str) -> bytes | None:
    """Only allow known app/profile pairs. Render in the sync route's worker thread."""
    if app_id not in _APPS or profile not in _PROFILES:
        return None
    return asyncio.run(_render(app_id, profile))
