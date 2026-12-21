"""Converting settings written by older PixelHub versions. Frozen: never edit, only add.

Up to Phase 4 the display had one rotation playlist (``rotation``: enabled,
default dwell, items) and a manual selection (``selected``: app) shown while
rotation was off. Phase 5 keeps that playlist as "Default": the display shows
it when rotation was on, else the selected app.
"""

from __future__ import annotations

from typing import Any

LEGACY_DWELL = 30
LEGACY_SELECTED = "clock"


def automation_from_rotation(rotation: object, selected: object) -> dict[str, Any]:
    """The ``automation`` document equivalent to an old ``rotation`` and ``selected``.

    Tolerant of malformed input (it is validated after conversion like any stored
    value); what cannot be read falls back to the old defaults.
    """
    old = rotation if isinstance(rotation, dict) else {}
    chosen = selected if isinstance(selected, dict) else {}
    items = old.get("items")
    dwell = old.get("default_dwell_s", LEGACY_DWELL)
    playlist = {
        "id": "default",
        "name": "Default",
        "default_dwell_s": dwell,
        "items": items if isinstance(items, list) else [],
    }
    if old.get("enabled") is True:
        default: dict[str, Any] = {"kind": "playlist", "playlist": "default"}
    else:
        default = {"kind": "app", "app": chosen.get("app", LEGACY_SELECTED)}
    return {"playlists": [playlist], "default": default}
