from __future__ import annotations

import os
from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.auth import passwords
from pixelhub.config import BootConfig
from tests.golden import UPDATE_ENV

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

FIXED = "2026-11-28T21:47:38+00:00"


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No PIXELHUB_* variables from the developer's machine leak in; data stays in tmp_path."""
    for name in list(os.environ):
        if name.startswith("PIXELHUB_") and name != UPDATE_ENV:
            monkeypatch.delenv(name)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def _fast_password_hashing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Production scrypt cost is deliberately slow; tests only need the same code path."""
    monkeypatch.setattr(passwords, "N", 2**8)


@pytest.fixture
def make_boot(tmp_path: Path) -> Callable[..., BootConfig]:
    def factory(**overrides: Any) -> BootConfig:
        boot = BootConfig(data_dir=tmp_path / "data", fixed_time=datetime.fromisoformat(FIXED))
        return replace(boot, **overrides)

    return factory
