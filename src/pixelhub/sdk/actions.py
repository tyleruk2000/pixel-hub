"""App actions: named controls an app offers (start, pause, next...).

An app lists them in ``manifest.actions`` and implements ``AppPlugin.on_action``. The
web UI shows them as buttons, ``POST /api/apps/{id}/actions/{action}`` runs them, the
MQTT ``set/action`` command too, and a display's input (``select``, ``next``...) runs
the first available action whose ``input`` matches when ``on_input`` does not handle
it. See docs/plugins.md.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from pixelhub.sdk.input import InputAction

ACTION_ID_PATTERN = r"^[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*$"
MAX_ACTIONS = 16


class ActionError(Exception):
    """Raised by ``on_action`` to refuse an action (the API answers ``409`` with it)."""


class AppAction(BaseModel):
    """One control. ``when`` names a key of ``state()``: the action is offered only while
    that value is truthy (e.g. ``"can_pause"``); without it, always."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1, max_length=40, pattern=ACTION_ID_PATTERN)
    label: str = Field(min_length=1, max_length=24)
    icon: str | None = Field(default=None, max_length=40, pattern=ACTION_ID_PATTERN)
    when: str | None = Field(default=None, min_length=1, max_length=40)
    input: InputAction | None = Field(
        default=None,
        description="Display input that runs this action when the app does not handle it "
        "in on_input (the first available match wins)",
    )

    def available(self, state: Mapping[str, Any]) -> bool:
        return self.when is None or bool(state.get(self.when))


def drop_fields(data: Any, *names: str) -> Any:  # noqa: ANN401 - raw stored JSON
    """For a config's ``model_validator(mode="before")``: ignore fields an older version
    stored, so saved settings keep loading after a field is removed."""
    if isinstance(data, dict):
        return {key: value for key, value in data.items() if key not in names}
    return data
