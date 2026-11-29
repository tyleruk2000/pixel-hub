"""Input from touch screens and buttons, as apps receive it (``AppPlugin.on_input``)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

InputAction = Literal["next", "previous", "select", "back", "home", "refresh"]
"""Named actions (docs/display-protocol.md §9). Devices report taps, swipes and buttons;
the server maps them to these before an app sees them."""


@dataclass(frozen=True, slots=True)
class InputEvent:
    action: InputAction
    x: int | None = None
    """For taps and long presses: upright coordinates on the canvas the app renders."""
    y: int | None = None
    target: str = ""
    """The display target the input came from."""
