"""Validated cumulative readings and projections over observed sample times."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Self

from pydantic import AliasChoices, AwareDatetime, BaseModel, ConfigDict, Field, model_validator

MAX_POINTS = 96
MIN_POINTS = 3
MIN_SECONDS = 120
Amount = Annotated[float, Field(strict=True, ge=0, le=1e15, allow_inf_nan=False)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Window(_Strict):
    start: AwareDatetime
    end: AwareDatetime = Field(validation_alias=AliasChoices("end", "resets_at"))

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end <= self.start:
            raise ValueError("window end must follow start")
        return self

    def monthly(self) -> bool:
        start = self.start.astimezone(UTC)
        first = start.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return first == start and self.end == (first + timedelta(days=31)).replace(day=1)


class Usage(_Strict):
    provider: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._+-]{0,23}$")
    window: Window | None = None
    used: Amount
    limit: Amount | None = Field(default=None, ge=1e-12)
    unit: str = Field(pattern=r"^[A-Za-z%][A-Za-z0-9%_-]{0,9}$")
    sessions: int | None = Field(default=None, strict=True, ge=0, le=10**9)
    estimated: bool = Field(default=False, strict=True)
    cumulative: bool = Field(default=True, strict=True)

    @property
    def percent(self) -> float | None:
        return self.used / self.limit * 100 if self.limit else None


def hourly_rate(points: list[tuple[float, float]]) -> float | None:
    """Least-squares slope. Shift timestamps first to avoid cancellation."""
    if len(points) < MIN_POINTS or points[-1][0] - points[0][0] < MIN_SECONDS:
        return None
    hours = [(t - points[0][0]) / 3600 for t, _ in points]
    mean_t = sum(hours) / len(hours)
    mean_y = sum(y for _, y in points) / len(points)
    cross = sum((x - mean_t) * (y - mean_y) for x, (_, y) in zip(hours, points, strict=True))
    return max(0, cross / sum((x - mean_t) ** 2 for x in hours))


class History(_Strict):
    """One slot in app storage. Never retain push tokens or raw payloads."""

    source: str
    usage: Usage
    points: list[tuple[float, Amount]] = Field(min_length=1, max_length=MAX_POINTS)

    def matches(self, source: str, usage: Usage) -> bool:
        return (
            self.source == source
            and self.usage.provider == usage.provider
            and self.usage.unit == usage.unit
            and self.usage.estimated == usage.estimated
            and self.usage.cumulative == usage.cumulative
        )

    def advance(self, usage: Usage, at: float, hours: int) -> History:
        if at <= self.points[-1][0]:
            return self
        points = []
        if usage.cumulative and self.usage.window == usage.window and usage.used >= self.usage.used:
            points = [point for point in self.points if point[0] >= at - hours * 3600]
        points.append((at, usage.used))
        return History(source=self.source, usage=usage, points=points[-MAX_POINTS:])

    def forecast(self) -> tuple[float | None, datetime | None, float | None]:
        rate = hourly_rate(self.points)
        usage = self.usage
        at = datetime.fromtimestamp(self.points[-1][0], tz=UTC)
        exhausted = None
        month_end = None
        if rate is not None and usage.window and usage.unit == "USD" and usage.window.monthly():
            month_end = usage.used + rate * (usage.window.end - at).total_seconds() / 3600
        if usage.limit is not None and rate and usage.used < usage.limit:
            hours = (usage.limit - usage.used) / rate
            end = usage.window.end if usage.window else datetime.max.replace(tzinfo=UTC)
            if hours < (end - at).total_seconds() / 3600:
                exhausted = at + timedelta(hours=hours)
        return rate, exhausted, month_end


@dataclass(frozen=True, slots=True)
class View:
    source: str
    history: History | None = None
    notice: str = ""
    simulated: bool = False
    expires: datetime | None = None

    def state(self) -> dict[str, Any]:
        usage = self.history.usage if self.history else None
        rate, full, month = self.history.forecast() if self.history else (None, None, None)
        return {
            "provider": usage.provider if usage else self.source,
            "status": self.notice or "ok",
            "simulated": self.simulated,
            "estimated": usage.estimated if usage else False,
            "unit": usage.unit if usage else None,
            "used": usage.used if usage else None,
            "limit": usage.limit if usage else None,
            "percent": usage.percent if usage else None,
            "sessions": usage.sessions if usage else None,
            "resets_at": usage.window.end.isoformat() if usage and usage.window else None,
            "rate_per_hour": rate,
            "exhaustion_at": full.isoformat() if full else None,
            "month_end_usd": month,
            "forecast_estimated": rate is not None,
            "history": [list(p) for p in self.history.points] if self.history else [],
        }
