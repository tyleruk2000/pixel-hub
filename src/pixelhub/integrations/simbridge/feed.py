"""``SimBridgeFeed``: the latest bridge data for one simulator, as a push provider.

Apps subscribe with ``ctx.subscribe(SimBridgeFeed("iracing"))`` and list
``SIM_BRIDGE`` in ``required_providers``. Snapshots go stale ``STALE_AFTER``
after the last message (the bridge sends at least one a second while a sim
runs), so a closed sim or a sleeping gaming PC turns into an idle screen within
seconds. In simulation mode the bundled recordings play in a loop.
"""

from __future__ import annotations

import asyncio
from collections.abc import Hashable
from datetime import timedelta
from typing import TYPE_CHECKING

from pixelhub.integrations.simbridge.recordings import RecordedSim
from pixelhub.integrations.simbridge.service import current
from pixelhub.integrations.simbridge.state import SimState
from pixelhub.providers import PushProvider, PushSink

SIM_BRIDGE = "sim-bridge"
STALE_AFTER = timedelta(seconds=5)

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.integrations.simbridge.service import SimBridgeService


class SimBridgeFeed(PushProvider[SimState]):
    id = SIM_BRIDGE
    source = "sim bridge"
    refresh_interval = timedelta(milliseconds=500)
    """Only the simulated sampling period: live data is pushed as it arrives."""
    stale_after = STALE_AFTER

    def __init__(self, sim: str, service: SimBridgeService | None = None) -> None:
        self.sim = sim
        self._service = service

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.sim,)

    async def listen(self, sink: PushSink[SimState]) -> None:
        service = self._service or current()
        if service is None:
            raise RuntimeError("the sim bridge service is not running")
        remove = service.listen(self.sim, lambda state: sink.value(state, _latest(state)))
        try:
            sink.ok()
            await asyncio.get_running_loop().create_future()  # until cancelled
        finally:
            remove()

    def simulated(self) -> RecordedSim:
        return RecordedSim.bundled(self.sim)


def _latest(state: SimState) -> datetime | None:
    stamps = [s.received_at for s in (state.status, state.telemetry, state.session) if s]
    return max(stamps) if stamps else None
