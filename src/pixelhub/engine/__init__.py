"""Render sessions, frame scheduling, change detection and fan-out.

Knows nothing about HTTP or hardware: consumers attach ``FrameSink`` objects.
"""

from pixelhub.engine.engine import (
    Attachment,
    Engine,
    EngineClosedError,
    UnsupportedGeometryError,
)
from pixelhub.engine.frame import Frame, FrameSink, LatestFrameSlot
from pixelhub.engine.runtime import AppServices, next_boundary
from pixelhub.engine.session import RenderSession, SessionKey

__all__ = [
    "AppServices",
    "Attachment",
    "Engine",
    "EngineClosedError",
    "Frame",
    "FrameSink",
    "LatestFrameSlot",
    "RenderSession",
    "SessionKey",
    "UnsupportedGeometryError",
    "next_boundary",
]
