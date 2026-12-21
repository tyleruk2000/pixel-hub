"""iRacing through ``pyirsdk`` (MIT, https://github.com/kutu/pyirsdk), imported lazily.

pyirsdk maps iRacing's shared memory (``Local\\IRSDKMemMapFileName``) read-only;
iRacing updates it at 60 Hz. Each poll freezes the newest variable buffer (so one
sample is consistent), reads what we send, and unfreezes it. The session info
YAML is parsed only when ``SessionInfoUpdate`` changes. Everything here works on
anything with pyirsdk's surface, so tests and replay mode use a pure-Python fake.
"""

from __future__ import annotations

import importlib.util
import logging
import os
from collections.abc import Callable
from typing import Any, Protocol

from pixelhub_bridge.protocol import Sample, clean
from pixelhub_bridge.sources import iracing_normalise as norm
from pixelhub_bridge.sources.base import SourceLostError

log = logging.getLogger(__name__)
STANDINGS_EVERY_S = 0.5


class IrsdkLike(Protocol):
    """The part of ``irsdk.IRSDK`` the adapter uses."""

    is_initialized: bool

    @property
    def is_connected(self) -> bool: ...

    @property
    def session_info_update(self) -> int: ...

    def startup(self) -> bool: ...
    def shutdown(self) -> None: ...
    def freeze_var_buffer_latest(self) -> None: ...
    def unfreeze_var_buffer_latest(self) -> None: ...
    def __getitem__(self, key: str) -> Any: ...  # noqa: ANN401


def real_sdk() -> IrsdkLike:
    import irsdk  # noqa: PLC0415 - optional, Windows only

    sdk: IrsdkLike = irsdk.IRSDK()
    return sdk


class IRacingSource:
    sim = "iracing"
    poll_interval = 1 / 30

    def __init__(self, factory: Callable[[], IrsdkLike] = real_sdk) -> None:
        self._factory = factory
        self._sdk: IrsdkLike | None = None
        self._session_update = -1
        self._session: dict[str, Any] | None = None
        self._excluded: set[int] = set()
        self._standings_at = 0.0
        self._on_pit_road: bool | None = None
        self._lap_completed: int | None = None

    def available(self) -> tuple[bool, str]:
        if self._factory is not real_sdk:
            return True, "test SDK"
        if os.name != "nt":
            return False, "iRacing runs on Windows only"
        if importlib.util.find_spec("irsdk") is None:
            return False, "pyirsdk is not installed (pip install pixelhub-sim-bridge[iracing])"
        return True, "pyirsdk"

    def open(self) -> bool:
        if self._sdk is None:
            self._sdk = self._factory()
        sdk = self._sdk
        if not (sdk.is_initialized and sdk.is_connected) and not sdk.startup():
            return False
        if not sdk.is_connected:
            sdk.shutdown()
            return False
        self._session_update = -1
        self._on_pit_road = None
        self._lap_completed = None
        log.info("iRacing found")
        return True

    def close(self) -> None:
        if self._sdk is not None:
            self._sdk.shutdown()
        self._sdk = None

    def version(self) -> str | None:
        return None

    def read(self, now: float) -> list[Sample]:
        sdk = self._sdk
        if sdk is None or not (sdk.is_initialized and sdk.is_connected):
            raise SourceLostError("iRacing closed")
        sdk.freeze_var_buffer_latest()
        try:
            return self._read(sdk, now)
        finally:
            sdk.unfreeze_var_buffer_latest()

    def _read(self, sdk: IrsdkLike, now: float) -> list[Sample]:
        def get(name: str) -> Any:  # noqa: ANN401
            return sdk[name]

        samples: list[Sample] = []
        telemetry = clean(norm.telemetry(get))
        update = sdk.session_info_update
        if update != self._session_update or self._session is None:
            info = {key: sdk[key] or {} for key in ("WeekendInfo", "SessionInfo", "DriverInfo")}
            self._session = clean(norm.session(info, telemetry["session_num"]))
            self._session_update = update
            self._excluded = {
                d["car_idx"]
                for d in self._session["drivers"]
                if d["is_pace_car"] or d["is_spectator"]
            }
        elif self._session.get("session_num") != telemetry["session_num"]:
            self._session_update = -1  # a new session in the same event: re-read next poll
        samples.append(Sample(self.sim, "session", self._session, now))
        samples.append(Sample(self.sim, "telemetry", telemetry, now))
        if now - self._standings_at >= STANDINGS_EVERY_S:
            self._standings_at = now
            samples.append(
                Sample(self.sim, "standings", clean(norm.standings(get, self._excluded)), now)
            )
        samples.extend(self._events(telemetry, now))
        return samples

    def _events(self, telemetry: dict[str, Any], now: float) -> list[Sample]:
        events: list[Sample] = []
        on_pit = bool(telemetry["on_pit_road"])
        if self._on_pit_road is not None and on_pit != self._on_pit_road:
            kind = "pit_entry" if on_pit else "pit_exit"
            events.append(Sample(self.sim, "event", {"type": kind, "lap": telemetry["lap"]}, now))
        self._on_pit_road = on_pit
        done = telemetry["lap_completed"]
        if self._lap_completed is not None and done > self._lap_completed and done > 0:
            events.append(
                Sample(
                    self.sim,
                    "event",
                    {"type": "lap", "lap": done, "lap_time_s": telemetry["lap_last_s"]},
                    now,
                )
            )
        self._lap_completed = done
        return events
