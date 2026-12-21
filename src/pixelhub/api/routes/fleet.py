"""Management-only display map, reviewed group controls and sampled screen diagnostics."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, model_validator

from pixelhub.api.deps import HubDep, csrf_guard, require_session
from pixelhub.api.routes.targets import TargetStatus, target_out
from pixelhub.api.routes.wrapped import sample_year
from pixelhub.core.devices import AssignmentConflictError
from pixelhub.core.hub import Hub
from pixelhub.dashboards.model import MAX_BROWSER_SCREENS, BrowserId
from pixelhub.devices.targets import (
    MAX_TARGETS,
    Assignment,
    FollowMain,
    ShowApp,
    ShowPlaylist,
    TargetId,
)
from pixelhub.engine.tasks import cancel_and_wait, spawn
from pixelhub.sdk.storage import StorageError

INTERVAL = 300
HISTORY = 36
ScreenId = TargetId | BrowserId
Name = Annotated[str, StringConstraints(min_length=1, max_length=40, strip_whitespace=True)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Point(_Model):
    x: int = Field(ge=0, le=100, strict=True)
    y: int = Field(ge=0, le=100, strict=True)


class Plan(_Model):
    rooms: list[Name] = Field(
        default_factory=lambda: ["Living room", "Kitchen", "Study", "Bedroom", "Hall", "Studio"],
        min_length=6,
        max_length=6,
    )
    positions: dict[ScreenId, Point] = Field(
        default_factory=dict, max_length=MAX_TARGETS + MAX_BROWSER_SCREENS + 1
    )


class Choice(_Model):
    group: Name | None
    assignment: FollowMain | ShowApp | ShowPlaylist | None
    brightness: Literal["keep", "main"] | Annotated[int, Field(strict=True, ge=0, le=100)]

    @model_validator(mode="after")
    def change(self) -> Self:
        if self.assignment is None and self.brightness == "keep":
            raise ValueError("Choose content or brightness to change.")
        return self


class Settings(_Model):
    revision: int = Field(default=0, ge=0)
    plan: Plan = Field(default_factory=Plan)
    presets: dict[Name, Choice] = Field(default_factory=dict, max_length=20)


class Reviewed(_Model):
    assignment: Assignment
    brightness: int | None


class Apply(Choice):
    expected: dict[TargetId, Reviewed] = Field(min_length=1, max_length=MAX_TARGETS)


class Sample(_Model):
    at: datetime
    status: TargetStatus
    rssi: int | None
    frames: int


def _samples(hub: Hub) -> dict[str, Sample]:
    now = hub.clock.now()
    samples = {}
    for runtime in hub.targets.all():
        target = target_out(hub, runtime.id)
        physical = target.kind == "device"
        samples[target.id] = Sample(
            at=now,
            status=target.status,
            rssi=target.telemetry.rssi_dbm if target.status == "online" else None,
            frames=target.telemetry.frames_sent if physical else runtime.frames.value,
        )
    return samples


_samples_schema = TypeAdapter(list[Sample])


def _history(hub: Hub, key: str) -> list[Sample]:
    return _samples_schema.validate_python(hub.app_data.storage("_fleet").get(key, []))


def record_samples(hub: Hub) -> None:
    """Keep one bounded series per independent target. Never store network addresses or logs."""
    store = hub.app_data.storage("_fleet")
    current = _samples(hub)
    for key in set(store.keys()) - current.keys():
        if key != "settings":
            store.delete(key)
    for key, sample in current.items():
        series = _history(hub, key)
        if series and (sample.at - series[-1].at).total_seconds() < INTERVAL:
            continue
        series.append(sample)
        store.set(key, [entry.model_dump(mode="json") for entry in series[-HISTORY:]])


async def _sample_loop(hub: Hub) -> None:
    while True:
        for collect in (record_samples, sample_year):
            try:
                collect(hub)
            except Exception:  # Isolate independent observers and retry on the next tick.
                logging.getLogger(__name__).exception("Skipping %s observation", collect.__name__)
        await hub.clock.sleep_until(hub.clock.now() + timedelta(seconds=INTERVAL))


@asynccontextmanager
async def _monitor(app: FastAPI) -> AsyncIterator[None]:
    task = spawn(_sample_loop(app.state.hub), "screen-doctor")
    try:
        yield
    finally:
        await cancel_and_wait(task)


router = APIRouter(
    prefix="/api/fleet",
    tags=["displays"],
    dependencies=[Depends(require_session), Depends(csrf_guard)],
    lifespan=_monitor,
)


@router.get("/history")
async def history(hub: HubDep) -> dict[str, list[Sample]]:
    """Append a live observation in the response only. Viewing the graph never writes."""
    return {key: [*_history(hub, key), now] for key, now in _samples(hub).items()}


def _screen_ids(hub: Hub) -> set[str]:
    return {"main", *(r.id for r in hub.targets.all()), *(b.id for b in hub.dashboards.screens())}


@router.get("/settings")
async def settings(hub: HubDep) -> Settings:
    value = Settings.model_validate(hub.app_data.storage("_fleet").get("settings", {}))
    active = _screen_ids(hub)
    value.plan.positions = {key: p for key, p in value.plan.positions.items() if key in active}
    return value


@router.put("/settings")
async def save_settings(body: Settings, hub: HubDep) -> Settings:
    current = await settings(hub)
    if current.revision != body.revision:
        raise HTTPException(409, "The plan or presets changed. Reload before saving.")
    active = _screen_ids(hub)
    if not body.plan.positions.keys() <= active:
        raise HTTPException(409, "A display was removed. Reload the floor plan.")
    body.revision += 1
    store = hub.app_data.storage("_fleet")
    try:
        store.set("settings", body.model_dump(mode="json"))
    except StorageError as exc:
        raise HTTPException(
            422, "Plan storage is full. Shorten room names or remove a preset."
        ) from exc
    await store.flush()
    return body


@router.post("/apply")
async def apply(body: Apply, hub: HubDep) -> list[str]:
    """Use the current membership only if it exactly matches the operator's review."""
    try:
        await hub.devices.set_group(
            body.group,
            {key: (old.assignment, old.brightness) for key, old in body.expected.items()},
            body.assignment,
            body.brightness,
        )
    except AssignmentConflictError as exc:
        raise HTTPException(
            409, "The group or a display changed. Review the displays again."
        ) from exc
    return list(body.expected)
