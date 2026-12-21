from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from pixelhub.sdk import AppManifest, DisplayMode

BASE: dict[str, Any] = {"id": "weather", "name": "Weather", "version": "1.2.3"}


def test_defaults() -> None:
    manifest = AppManifest(**BASE)
    assert manifest.display_modes == (DisplayMode.MATRIX,)
    assert manifest.refresh_interval is None
    assert manifest.frame_interval == 1.0
    assert manifest.required_providers == ()


@pytest.mark.parametrize("app_id", ["clock", "f1-live", "uk_rail", "a1"])
def test_valid_ids(app_id: str) -> None:
    assert AppManifest(**{**BASE, "id": app_id}).id == app_id


@pytest.mark.parametrize("app_id", ["Clock", "1clock", "a", "my app", "a--b", "-a", "a-", "../x"])
def test_invalid_ids(app_id: str) -> None:
    with pytest.raises(ValidationError, match="id"):
        AppManifest(**{**BASE, "id": app_id})


@pytest.mark.parametrize(
    "overrides",
    [
        {"version": "1.0"},
        {"display_modes": []},
        {"display_modes": ["matrix", "matrix"]},
        {"display_modes": ["hologram"]},
        {"frame_interval": 0.001},
        {"refresh_interval": 0},
        {"min_width": 0},
        {"unexpected": True},
    ],
)
def test_invalid_fields(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        AppManifest(**{**BASE, **overrides})


def test_manifest_is_immutable() -> None:
    manifest = AppManifest(**BASE)
    with pytest.raises(ValidationError):
        manifest.name = "Other"  # type: ignore[misc]
