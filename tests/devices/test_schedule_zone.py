"""Host-local schedules must return a zone Intl.DateTimeFormat can display."""

from __future__ import annotations

from datetime import timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import TZPATH

import pytest

from pixelhub.scheduler import localtime
from tests.apiclient import running

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.config import BootConfig


def test_anonymous_host_zone_uses_signed_offset(
    make_boot: Callable[..., BootConfig], monkeypatch: pytest.MonkeyPatch
) -> None:
    zone = timezone(timedelta(hours=-3, minutes=-30), "Local system time")
    monkeypatch.setattr("pixelhub.core.hub.host_zone", lambda _now: zone)
    with running(make_boot()) as client:
        assert client.get("/api/automation").json()["timezone"] == "-03:30"
        assert client.put("/api/settings/general", json={"timezone": "Europe/London"}).is_success
        assert client.get("/api/automation").json()["timezone"] == "Europe/London"


def test_host_symlink_preserves_iana_zone(
    make_boot: Callable[..., BootConfig], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    key = "Australia/Sydney"
    zone = next((path for root in TZPATH if (path := Path(root) / key).is_file()), None)
    if zone is None:
        pytest.skip("No system tzdata files")
    link = tmp_path / "localtime"
    link.symlink_to(zone)
    monkeypatch.setattr(localtime, "HOST_ZONE_FILE", link)
    with running(make_boot()) as client:
        assert client.get("/api/automation").json()["timezone"] == key
