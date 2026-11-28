"""The display adapter interface."""

from __future__ import annotations

from typing import Protocol

from pixelhub.engine import FrameSink


class DisplayAdapter(FrameSink, Protocol):
    """A frame consumer with a fixed geometry (virtual matrix, headless PNG, HUB75, ...).

    Adapters receive frames through ``submit`` (which must not block the event
    loop) and never see apps.
    """

    @property
    def width(self) -> int: ...

    @property
    def height(self) -> int: ...
