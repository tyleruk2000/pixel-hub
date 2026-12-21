"""Drive a sim app through a bundled recording the way PixelHub would: the snapshot
moves through the recording and ``update`` runs once a second."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from pixelhub.integrations.simbridge.feed import SIM_BRIDGE, STALE_AFTER
from pixelhub.integrations.simbridge.recordings import RecordedSim
from pixelhub.sdk import Preferences, UpdateContext
from pixelhub.sdk.events import AppEvent
from pixelhub.sdk.testing import AppTester, snapshot

if TYPE_CHECKING:
    from pixelhub.sdk import AppContext, AppPlugin

T0 = datetime(2026, 11, 29, 19, 0, tzinfo=UTC)


class SimReplay:
    def __init__(
        self,
        app: AppPlugin[Any],
        sim: str,
        preferences: Preferences | None = None,
    ) -> None:
        self.recording = RecordedSim.bundled(sim)
        self.events: list[AppEvent] = []
        self.offset = 0.0
        self.tester = AppTester(
            app, now=T0, preferences=preferences or Preferences(), data={SIM_BRIDGE: None}
        )
        base = self.tester.context

        def context() -> AppContext:
            return dataclasses.replace(
                base(), _emit_event=self.events.append, app_id=app.manifest.id
            )

        self.tester.context = context  # type: ignore[method-assign]

    @property
    def now(self) -> datetime:
        return T0 + timedelta(seconds=self.offset)

    async def start(self) -> None:
        await self.tester.start()
        self._set()

    def _set(self) -> None:
        self.tester.now = self.now
        state = self.recording.at_offset(self.offset, self.now)
        stamps = [s.received_at for s in (state.status, state.telemetry) if s]
        at = max(stamps) if stamps else self.now
        self.tester.subscriptions[SIM_BRIDGE].set(
            snapshot(state, at, simulated=True, stale_after=STALE_AFTER)
        )

    async def run_to(self, offset: float, step: float = 1.0) -> None:
        while self.offset < offset:
            self.offset = min(offset, self.offset + step)
            self._set()
            await self.tester.app.update(
                UpdateContext(self.now, lambda: None, self.tester.preferences)
            )
