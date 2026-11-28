"""Response models for the read-only REST API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

from pixelhub.sdk import AppManifest, HealthStatus

PROTOCOL_VERSION = 1


class PluginProblemOut(BaseModel):
    source: str
    message: str


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    apps: dict[str, HealthStatus]
    problems: list[PluginProblemOut]


class AppOut(BaseModel):
    manifest: AppManifest
    source: Literal["builtin", "local"]
    config_schema: dict[str, Any]
    health: HealthStatus
    running: bool


class AppStateOut(BaseModel):
    app: str
    running: bool
    state: dict[str, Any]


class DisplayOut(BaseModel):
    width: int
    height: int
    brightness: int
    active_app: str
    protocol: int = PROTOCOL_VERSION
