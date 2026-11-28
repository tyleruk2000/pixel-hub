from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.config import Settings
from tests.golden import UPDATE_ENV

if TYPE_CHECKING:
    from collections.abc import Callable


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No PIXELHUB_* variables or ./pixelhub.toml from the developer's machine leak in."""
    for name in list(os.environ):
        if name.startswith("PIXELHUB_") and name != UPDATE_ENV:
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def make_settings(tmp_path: Path) -> Callable[..., Settings]:
    def factory(**overrides: Any) -> Settings:
        data: dict[str, Any] = {"data_dir": tmp_path / "data"}
        data.update(overrides)
        return Settings(**data)

    return factory
