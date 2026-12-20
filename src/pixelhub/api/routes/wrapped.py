"""Opt-in, local annual observations. Never start a provider for a recap."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from pixelhub.api.deps import HubDep, csrf_guard, require_session
from pixelhub.core.hub import Hub

router = APIRouter(
    prefix="/api/wrapped",
    tags=["displays"],
    dependencies=[Depends(require_session), Depends(csrf_guard)],
)
MAX_IDS = 600
KEEP_YEARS = 5
PERIOD = timedelta(minutes=5)


class Year(BaseModel):
    start: datetime
    last: datetime | None = None
    samples: int = 0
    apps: dict[str, int] = Field(default_factory=dict)
    aircraft: int | None = None
    trains: int | None = None
    low: float | None = None
    high: float | None = None
    seen: set[str] = Field(default_factory=set)
    limited: bool = False

    def sighting(self, kind: str, identity: str | None) -> int:
        if not identity:
            return 0
        key = hashlib.sha256((kind + identity).encode()).hexdigest()[:12]
        if key in self.seen:
            return 0
        if len(self.seen) >= MAX_IDS:
            self.limited = True
            return 0
        self.seen.add(key)
        return 1


def _live(item: dict[str, Any] | None, now: datetime) -> bool:
    if not item or item.get("simulated") is not False or not item.get("fetched_at"):
        return False
    return timedelta() <= now - datetime.fromisoformat(item["fetched_at"]) <= timedelta(minutes=30)


def observe(year: Year, now: datetime, data: dict[str, Any], apps: list[str]) -> None:
    if year.last and now.date() != year.last.date():
        year.seen.clear()
    year.last = now
    year.samples += 1
    for name in apps:
        year.apps[name] = year.apps.get(name, 0) + 1
    air = data.get("aircraft", {})
    if _live(air, now):
        year.aircraft = (year.aircraft or 0) + sum(
            year.sighting("air", a.get("hex")) for a in air["aircraft"]
        )
    for station in data.get("uk_rail", {}).get("stations", []):
        if _live(station, now):
            year.trains = (year.trains or 0) + sum(
                year.sighting("rail", t.get("service_id"))
                for t in station["services"]
                if t.get("kind", "train") == "train"
            )
    weather = data.get("weather", {})
    value = (weather.get("current") or {}).get("temperature")
    if _live(weather, now) and value is not None:
        c = round((value - 32) * 5 / 9, 1) if weather.get("units") == "imperial" else value
        year.low = c if year.low is None else min(c, year.low)
        year.high = c if year.high is None else max(c, year.high)


def sample_year(hub: Hub) -> None:
    store = hub.app_data.storage("_wrapped")
    if not store.get("enabled"):
        return
    now = hub.clock.now().astimezone(hub.timezone())
    key = str(now.year)
    current = store.get(key)
    year = Year.model_validate(current) if current else Year(start=now)
    if year.last and now.timestamp() - year.last.timestamp() < PERIOD.total_seconds():
        return
    apps = [hub.display.value.app] + [r.app for r in hub.targets.all() if r.app]
    data: dict[str, Any] = {
        k: hub.app(k).plugin.state()
        for k in ("weather", "uk_rail", "aircraft")
        if k in hub.registry.apps and hub.engine.is_running(k)
    }
    observe(year, now, data, apps)
    store.set(key, year.model_dump(mode="json"))
    keys = store.keys()
    for stale in sorted(k for k in keys if k.isdigit())[:-KEEP_YEARS]:
        store.delete(stale)


class Options(BaseModel):
    enabled: bool
    erase: bool = False


@router.get("")
async def report(hub: HubDep) -> dict[str, Any]:
    store = hub.app_data.storage("_wrapped")
    years = [
        Year.model_validate(store.get(key)).model_dump(mode="json", exclude={"seen"})
        for key in sorted(store.keys(), reverse=True)
        if key.isdigit()
    ]
    return {"enabled": store.get("enabled", False), "years": years}


@router.put("")
async def configure(hub: HubDep, options: Options) -> dict[str, Any]:
    store = hub.app_data.storage("_wrapped")
    if options.erase:
        for key in store.keys():  # noqa: SIM118
            store.delete(key)
    store.set("enabled", options.enabled)
    sample_year(hub)
    await store.flush()
    return await report(hub)
