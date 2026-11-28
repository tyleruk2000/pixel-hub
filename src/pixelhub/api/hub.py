"""The objects request handlers share, created in the app's lifespan."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends
from starlette.requests import HTTPConnection

if TYPE_CHECKING:
    from pixelhub.config import Settings
    from pixelhub.engine import Engine
    from pixelhub.registry import AppRegistry


@dataclass(frozen=True, slots=True)
class Hub:
    settings: Settings
    registry: AppRegistry
    engine: Engine

    @property
    def active_app(self) -> str:
        """The app the main display shows (Phase 1: always ``default_app``)."""
        return self.settings.default_app


def get_hub(connection: HTTPConnection) -> Hub:
    hub: Hub = connection.app.state.hub
    return hub


HubDep = Annotated[Hub, Depends(get_hub)]
