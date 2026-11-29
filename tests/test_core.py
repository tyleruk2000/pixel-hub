"""Event log, watched values, app log capture, panel orientation and the setup screen."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from pixelhub.apps.setup import SetupScreenApp, SetupScreenConfig
from pixelhub.core.applogs import LINES_PER_APP, AppLogs
from pixelhub.core.events import HISTORY, SUBSCRIBER_BUFFER, EventLog
from pixelhub.core.hub import setup_address
from pixelhub.net.address import PublicAddress
from pixelhub.core.watch import Watched
from pixelhub.displays import to_panel
from pixelhub.engine import Frame
from pixelhub.render import Canvas
from pixelhub.sdk import RenderContext
from tests.fakes import T0, settle
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path


class Now:
    def __init__(self) -> None:
        self.at = T0

    def __call__(self) -> datetime:
        return self.at


def test_event_log_is_bounded_and_newest_first() -> None:
    log = EventLog(Now())
    for i in range(HISTORY + 10):
        log.emit("settings.changed", f"change {i}")
    events = log.recent()
    assert len(events) == HISTORY
    assert events[0].message == f"change {HISTORY + 9}"
    assert events[0].id > events[1].id


def test_identical_bursts_coalesce() -> None:
    now = Now()
    log = EventLog(now)
    first = log.emit("settings.changed", "Display 40%")
    now.at += timedelta(seconds=5)
    second = log.emit("settings.changed", "Display 40%")
    assert (second.id, second.repeats, second.at) == (first.id, 2, now.at)
    now.at += timedelta(seconds=60)
    third = log.emit("settings.changed", "Display 40%")
    assert third.id != first.id
    assert len(log.recent()) == 2


async def test_subscribers_get_events_and_drop_oldest_when_behind() -> None:
    log = EventLog(Now())
    queue = log.subscribe()
    for i in range(SUBSCRIBER_BUFFER + 3):
        log.emit("app.error", f"e{i}", level="error")
    assert queue.qsize() == SUBSCRIBER_BUFFER
    assert (await queue.get()).message == "e3"
    log.unsubscribe(queue)
    log.emit("auth", "after")
    assert queue.qsize() == SUBSCRIBER_BUFFER - 1


async def test_watched_value() -> None:
    cell = Watched(1)
    assert cell.set(1) is False
    waiter = asyncio.create_task(cell.wait_change(1))
    await settle()
    assert not waiter.done()
    assert cell.set(2) is True
    assert await waiter == 2
    assert await cell.wait_change(1) == 2  # already different: returns at once


def test_app_logs_route_by_module_or_tag() -> None:
    handler = AppLogs(lambda: {"clock": "pixelhub.apps.clock", "hello": "plugin_hello"})
    logger = logging.getLogger("tests.core.applogs")
    logger.addHandler(handler)
    logger.propagate = False
    try:
        logger.warning("tagged %d", 1, extra={"app_id": "clock"})
        logger.warning("untagged")
        try:
            raise ValueError("bad feed")  # noqa: TRY301
        except ValueError:
            logger.exception("update failed", extra={"app_id": "hello"})
    finally:
        logger.removeHandler(handler)
    plugin_logger = logging.getLogger("plugin_hello.sub")
    plugin_logger.addHandler(handler)
    plugin_logger.setLevel(logging.INFO)
    try:
        for i in range(LINES_PER_APP + 5):
            plugin_logger.info("line %d", i)
        logging.getLogger("plugin_hellothere").addHandler(handler)
        logging.getLogger("plugin_hellothere").warning("not hello")
    finally:
        plugin_logger.removeHandler(handler)
        logging.getLogger("plugin_hellothere").removeHandler(handler)
    [clock_line] = handler.lines("clock")
    assert (clock_line.level, clock_line.message) == ("warning", "tagged 1")
    hello = handler.lines("hello")
    assert len(hello) == LINES_PER_APP
    assert hello[-1].message == f"line {LINES_PER_APP + 4}"
    assert handler.lines("nope") == []


def test_to_panel_rotates_for_mounting() -> None:
    # 2x1 upright frame: red then green.
    frame = Frame("a", 2, 1, bytes([255, 0, 0, 0, 255, 0]), T0)
    assert to_panel(frame, 0) is frame
    turned = to_panel(frame, 90)
    assert (turned.width, turned.height) == (1, 2)
    assert turned.data == bytes([0, 255, 0, 255, 0, 0])  # anticlockwise: right end on top
    assert to_panel(frame, 180).data == bytes([0, 255, 0, 255, 0, 0])
    assert to_panel(frame, 270).data == bytes([255, 0, 0, 0, 255, 0])
    with pytest.raises(ValueError, match="rotation"):
        to_panel(frame, 45)


@pytest.mark.parametrize(("width", "height"), [(128, 64), (64, 64), (64, 32)])
def test_setup_screen_golden(tmp_path: Path, width: int, height: int) -> None:
    app = SetupScreenApp(SetupScreenConfig(address="192.168.1.50:8080", code="K7QM-3XPA"))
    canvas = Canvas(width, height)
    app.render(canvas, RenderContext(T0, width, height, 100, lambda: None))
    assert_golden(canvas.image, f"setup_{width}x{height}", tmp_path)


def test_setup_address() -> None:
    known = PublicAddress("http://192.168.1.9:8080", "detected", container=False)
    assert setup_address(known, 8080) == "192.168.1.9:8080"
    unknown = PublicAddress(None, "container", container=True)
    assert setup_address(unknown, 8080) == "THIS DEVICE'S IP:8080"
