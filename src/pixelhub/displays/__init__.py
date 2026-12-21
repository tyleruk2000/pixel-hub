"""Display adapters. They consume frames and never see apps."""

from pixelhub.displays.base import DisplayAdapter
from pixelhub.displays.headless import HeadlessDisplay
from pixelhub.displays.orientation import to_panel
from pixelhub.displays.virtual import VirtualDisplay

__all__ = ["DisplayAdapter", "HeadlessDisplay", "VirtualDisplay", "to_panel"]
