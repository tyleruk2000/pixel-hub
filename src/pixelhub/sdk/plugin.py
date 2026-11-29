"""The ``AppPlugin`` base class every app subclasses."""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar, Generic, TypeVar

from pydantic import BaseModel, ConfigDict

from pixelhub.sdk.actions import ActionError

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.render.canvas import Canvas
    from pixelhub.sdk.context import AppContext, RenderContext, UpdateContext
    from pixelhub.sdk.input import InputEvent
    from pixelhub.sdk.manifest import AppManifest


class HealthState(StrEnum):
    OK = "ok"
    DEGRADED = "degraded"
    FAILED = "failed"


class HealthStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: HealthState
    message: str | None = None

    @classmethod
    def ok(cls) -> HealthStatus:
        return cls(status=HealthState.OK)

    @classmethod
    def degraded(cls, message: str) -> HealthStatus:
        return cls(status=HealthState.DEGRADED, message=message)

    @classmethod
    def failed(cls, message: str) -> HealthStatus:
        return cls(status=HealthState.FAILED, message=message)


class NoConfig(BaseModel):
    """Config model for apps without options."""

    model_config = ConfigDict(extra="forbid")


ConfigT = TypeVar("ConfigT", bound=BaseModel)


class AppPlugin(ABC, Generic[ConfigT]):
    """Base class for apps.

    Subclasses set ``manifest`` and ``Config`` (a Pydantic model; its JSON
    schema is the app's config schema) and implement ``render``. The registry
    validates the user's config with ``Config`` and passes it to ``__init__``.

    Keep the three concerns apart: ``update`` fetches data (may await, runs on
    ``manifest.refresh_interval``), ``state`` exposes a JSON-serialisable view
    model, ``render`` draws pixels synchronously with no I/O.
    """

    manifest: ClassVar[AppManifest]
    Config: ClassVar[type[BaseModel]] = NoConfig

    def __init__(self, config: ConfigT) -> None:
        self.config = config

    @classmethod
    def config_schema(cls) -> dict[str, Any]:
        return cls.Config.model_json_schema()

    async def start(self, ctx: AppContext) -> None:
        """Called before the first ``update`` when the app gains its first consumer.

        Subscribe to data providers and read credentials here, through ``ctx``.
        """

    async def stop(self) -> None:
        """Called when the app's last consumer leaves. Release resources here."""

    async def update(self, ctx: UpdateContext) -> None:
        """Refresh data. Runs once after ``start`` and then every ``refresh_interval``."""

    def state(self) -> dict[str, Any]:
        """JSON-serialisable view model for the API and the native dashboard."""
        return {}

    @abstractmethod
    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        """Draw the current state. Synchronous, no I/O, any size >= the manifest minimum."""

    def health(self) -> HealthStatus:
        """The app's own view of its health; the engine adds render/update failures."""
        return HealthStatus.ok()

    def on_input(self, event: InputEvent) -> bool:
        """A named action from a touch screen or button (``next``, ``previous``, ``select``...).

        Return True if the app handled it; its sessions then render again.
        Displays using the shared configuration also share app state. A display
        with custom app settings has its own instance and input state.
        Unhandled input runs the first available ``manifest.actions`` entry whose
        ``input`` matches, so apps with actions rarely need this.
        """
        del event
        return False

    async def on_action(self, action_id: str, ctx: AppContext) -> None:
        """Run one of ``manifest.actions`` (validated and offered per ``when`` already).

        ``ctx`` is a fresh ``AppContext`` (``ctx.source`` says where the action came
        from); its subscriptions are kept for this run. Raise ``ActionError`` to refuse.
        Sessions render again afterwards.
        """
        del ctx
        raise ActionError(f"{self.manifest.id} does not implement {action_id!r}")

    def next_change(self, ctx: RenderContext) -> datetime | None:
        """When the frame drawn for ``ctx`` is next expected to change, if the app knows.

        E-paper devices sleep until then (clamped by their refresh limits); None lets
        the server use the display's refresh interval.
        """
        del ctx
        return None
