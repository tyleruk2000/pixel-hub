"""The takeover alert screen: layout at several sizes, wrapping, priorities."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from pixelhub.apps.alert import AlertApp, AlertContent, layout_message, wrap
from pixelhub.render import load_font
from pixelhub.sdk import AppContext, NoConfig, Preferences
from pixelhub.sdk.events import AppEvent
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.testing import AppTester
from tests.fakes import T0
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

    from pixelhub.sdk.events import PriorityName

PLANE = AlertContent("Flights", "Aircraft overhead", "BAW123 A320 3,200 FT 4 KM N", "high")


async def render(content: AlertContent | None) -> AppTester:
    tester = AppTester(AlertApp(NoConfig(), feed=lambda: content), now=T0)
    await tester.start()
    return tester


@pytest.mark.parametrize(("width", "height"), [(128, 64), (64, 32), (192, 64)])
async def test_golden(tmp_path: Path, width: int, height: int) -> None:
    tester = await render(PLANE)
    assert_golden(tester.render(width, height).image, f"alert_{width}x{height}", tmp_path)


@pytest.mark.parametrize("priority", ["low", "normal", "critical"])
async def test_status_rule_follows_priority(tmp_path: Path, priority: PriorityName) -> None:
    content = AlertContent("Infra", "Service down: NAS", "HTTP 503 SINCE 14:02", priority)
    tester = await render(content)
    assert_golden(tester.render(128, 64).image, f"alert_{priority}_128x64", tmp_path)


async def test_without_an_alert() -> None:
    tester = await render(None)
    assert tester.render(128, 64).image.getbbox() is not None  # never blank
    assert tester.app.state() == {"alert": None}


async def test_state() -> None:
    tester = await render(PLANE)
    assert tester.app.state()["alert"]["title"] == "Aircraft overhead"


def test_wrapping_picks_the_largest_font_that_fits_two_lines() -> None:
    body = Rect(2, 9, 124, 46)
    font, lines = layout_message("AIRCRAFT OVERHEAD", body)
    assert (font.name, lines) == ("9x18B", ["AIRCRAFT", "OVERHEAD"])
    font, lines = layout_message("A MUCH LONGER MESSAGE THAN FITS IN LARGE TYPE", body)
    assert len(lines) <= 2
    assert all(font.text_width(line) <= body.width for line in lines)
    assert wrap("WORD", load_font("9x18B"), 10, 2) is None


def test_apps_emit_events_through_their_context() -> None:
    seen: list[AppEvent] = []
    ctx = AppContext(T0, Preferences(), lambda: None, _emit_event=seen.append, app_id="radar")
    ctx.emit_event("overhead", "Plane", priority=80, dedupe_key="abc")
    assert seen == [
        AppEvent(source="radar", kind="overhead", title="Plane", priority=80, dedupe_key="abc")
    ]
    with pytest.raises(ValidationError):
        ctx.emit_event("Not A Slug", "Plane")
