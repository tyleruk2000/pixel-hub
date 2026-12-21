"""What one frame needs, assembled from the latest snapshot and the app's trackers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from pixelhub.apps.iracing.model import (
    NONE,
    CarRow,
    FlagState,
    FuelPlan,
    ShiftLights,
    flag_state,
)

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.integrations.simbridge.protocol import (
        IRacingSession,
        IRacingStandings,
        IRacingTelemetry,
    )

KPH_PER_MPS = 3.6
MPH_PER_MPS = 2.236936
GAL_PER_L = 0.264172


@dataclass(frozen=True, slots=True)
class Units:
    imperial_speed: bool
    gallons: bool

    def speed(self, mps: float) -> int:
        return round(mps * (MPH_PER_MPS if self.imperial_speed else KPH_PER_MPS))

    @property
    def speed_label(self) -> str:
        return "MPH" if self.imperial_speed else "KPH"

    def fuel(self, litres: float | None) -> float | None:
        return None if litres is None else litres * (GAL_PER_L if self.gallons else 1.0)

    @property
    def fuel_label(self) -> str:
        return "GAL" if self.gallons else "L"

    def fuel_text(self, litres: float | None, digits: int = 1) -> str | None:
        value = self.fuel(litres)
        return None if value is None else f"{value:.{digits}f}"


@dataclass(frozen=True, slots=True)
class Summary:
    """The last session, kept for the idle and e-paper pages."""

    track: str
    session_type: str
    position: int | None
    class_position: int | None
    laps: int
    best_lap_s: float | None
    incidents: int | None
    irating: int | None
    licence: str
    ended_at: datetime | None
    simulated: bool | None = None  # summaries saved before source tracking
    # Timestamp the sample that last changed a reading. Do not rewrite a
    # stored summary just because another identical sample arrived.
    recorded_at: datetime | None = field(default=None, compare=False)


@dataclass(frozen=True, slots=True)
class View:
    tel: IRacingTelemetry
    session: IRacingSession | None
    standings: IRacingStandings | None
    plan: FuelPlan
    units: Units
    relative: list[CarRow]
    table: list[CarRow]
    simulated: bool
    stale: bool

    @property
    def flag(self) -> FlagState:
        return flag_state(self.tel.session_flags) if self.tel else NONE

    @property
    def lights(self) -> ShiftLights | None:
        return ShiftLights.of(self.session)

    @property
    def driving(self) -> bool:
        return self.tel.on_track and not self.tel.in_pit_stall

    @property
    def laps_text(self) -> str:
        total = self.session.session_laps if self.session else None
        lap = max(1, self.tel.lap)
        if total:
            return f"{min(lap, total)}/{total}"
        return str(lap)

    @property
    def remaining_text(self) -> str | None:
        """``3 TO GO`` for lap races, ``12:04`` for timed ones."""
        tel = self.tel
        if tel.session_laps_remain is not None and self.session and self.session.session_laps:
            return f"{tel.session_laps_remain} TO GO" if tel.session_laps_remain else "FINAL LAP"
        if tel.session_time_remain_s is not None:
            minutes, seconds = divmod(int(tel.session_time_remain_s), 60)
            hours, minutes = divmod(minutes, 60)
            return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"
        return None

    @property
    def incidents_text(self) -> str | None:
        count = self.tel.incidents
        if count is None:
            return None
        limit = self.session.incident_limit if self.session else None
        return f"{count}x/{limit}" if limit else f"{count}x"

    @property
    def player_class_colour(self) -> tuple[int, int, int] | None:
        return next((r.class_colour for r in self.relative if r.is_player), None)
