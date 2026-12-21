"""Public plugin API. Apps import from here and from nothing else in PixelHub.

This package must not import ``pixelhub.engine``, ``pixelhub.displays`` or
``pixelhub.api`` (enforced by tests). Test helpers live in ``pixelhub.sdk.testing``.
"""

from pixelhub.devices.capabilities import DisplayCapabilities, Technology
from pixelhub.providers import (
    Provider,
    ProviderKey,
    ProviderState,
    ProviderStatus,
    SimulatedSource,
    Snapshot,
    get_json,
)
from pixelhub.render import (
    RGB,
    Align,
    Bitmap,
    BitmapFont,
    Box,
    Canvas,
    ColorValue,
    load_font,
    parse_color,
)
from pixelhub.sdk import screen, widgets
from pixelhub.sdk.actions import ActionError, AppAction, drop_fields
from pixelhub.sdk.context import (
    AppContext,
    DataSubscription,
    Location,
    Preferences,
    RenderContext,
    UpdateContext,
)
from pixelhub.sdk.data import DataState, Freshness, format_age
from pixelhub.sdk.events import AppEvent
from pixelhub.sdk.input import InputAction, InputEvent
from pixelhub.sdk.manifest import AppCategory, AppManifest, DisplayMode
from pixelhub.sdk.plugin import AppPlugin, HealthState, HealthStatus, NoConfig
from pixelhub.sdk.profiles import RenderProfile
from pixelhub.sdk.screen import Rect, draw_data_notice, draw_frame, draw_notice, frame_layout
from pixelhub.sdk.storage import AppCache, AppStorage, StorageError
from pixelhub.sdk.topics import TopicLink, TopicMessage, TopicWatch
from pixelhub.sdk.types import TimeZoneName
from pixelhub.sdk.widgets import Cell, Column, PixelArt, Row

__all__ = [
    "RGB",
    "ActionError",
    "Align",
    "AppAction",
    "AppCache",
    "AppCategory",
    "AppContext",
    "AppEvent",
    "AppManifest",
    "AppPlugin",
    "AppStorage",
    "Bitmap",
    "BitmapFont",
    "Box",
    "Canvas",
    "Cell",
    "ColorValue",
    "Column",
    "DataState",
    "DataSubscription",
    "DisplayCapabilities",
    "DisplayMode",
    "Freshness",
    "HealthState",
    "HealthStatus",
    "InputAction",
    "InputEvent",
    "Location",
    "NoConfig",
    "PixelArt",
    "Preferences",
    "Provider",
    "ProviderKey",
    "ProviderState",
    "ProviderStatus",
    "Rect",
    "RenderContext",
    "RenderProfile",
    "Row",
    "SimulatedSource",
    "Snapshot",
    "StorageError",
    "Technology",
    "TimeZoneName",
    "TopicLink",
    "TopicMessage",
    "TopicWatch",
    "UpdateContext",
    "draw_data_notice",
    "draw_frame",
    "draw_notice",
    "drop_fields",
    "format_age",
    "frame_layout",
    "get_json",
    "load_font",
    "parse_color",
    "screen",
    "widgets",
]
