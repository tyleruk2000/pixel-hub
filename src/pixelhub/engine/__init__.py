"""Render sessions, frame scheduling, change detection and fan-out.

Knows nothing about HTTP or hardware: consumers attach ``FrameSink`` objects.
"""

from pixelhub.engine.engine import (
    Attachment,
    Engine,
    EngineClosedError,
    UnknownActionError,
    UnsupportedGeometryError,
)
from pixelhub.engine.frame import Frame, FrameSink, LatestFrameSlot
from pixelhub.engine.runtime import (
    ActionUnavailableError,
    AppServices,
    AppStartError,
    next_boundary,
)
from pixelhub.engine.session import RenderSession, SessionKey
from pixelhub.engine.views import DisplayView, Tone, convert_matrix_image, fallback_canvas

__all__ = [
    "ActionUnavailableError",
    "AppServices",
    "AppStartError",
    "Attachment",
    "DisplayView",
    "Engine",
    "EngineClosedError",
    "Frame",
    "FrameSink",
    "LatestFrameSlot",
    "RenderSession",
    "SessionKey",
    "Tone",
    "UnknownActionError",
    "UnsupportedGeometryError",
    "convert_matrix_image",
    "fallback_canvas",
    "next_boundary",
]
