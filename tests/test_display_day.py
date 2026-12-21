"""Run the long version from the repository with uv run python -m tests.test_display_day."""

from __future__ import annotations

import asyncio
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import psutil

from pixelhub.apps import BUILTIN_APPS
from pixelhub.config import BootConfig
from pixelhub.core.hub import open_hub
from pixelhub.devices.targets import ShowApp, WeeklySchedule
from pixelhub.scheduler.model import AppTarget, ScheduleRule
from pixelhub.sdk import RenderProfile
from pixelhub.settings import DataSettings, GeneralSettings, Location
from pixelhub.store import Store
from tests.fakes import FakeClock, settle


async def test_a_display_day(tmp_path: Path) -> None:
    samples = await exercise_day(tmp_path, step=900)
    assert len(samples) == 24
    assert samples[-1][1] > samples[0][1]


async def exercise_day(root: Path, step: int) -> list[tuple[int, int, int, int, int, int]]:
    """Run the real hub on a controlled clock. No sleeps, graphics mocks or live requests."""
    before = asyncio.all_tasks()
    clock = FakeClock(datetime(2026, 12, 18, tzinfo=UTC))
    store = Store.open(root)
    try:
        store.put_setting("data", DataSettings(simulate=True).model_dump(mode="json"))
        store.put_setting(
            "general",
            GeneralSettings(
                timezone="UTC", location=Location(name="London", latitude=51.5, longitude=-0.13)
            ).model_dump(mode="json"),
        )
    finally:
        store.close()
    hub = open_hub(BootConfig(data_dir=root), builtins=BUILTIN_APPS, clock=clock)
    await hub.start()
    rows = []
    process = psutil.Process()
    try:
        morning = ScheduleRule(
            id="morning",
            name="Morning",
            start="09:00",
            end="10:00",
            target=AppTarget(app="weather"),
        )
        wall = WeeklySchedule(default=AppTarget(app="clock"), rules=(morning,))
        targets = []
        for profile, assignment in (
            ("led-64x32", wall),
            ("led-128x64", ShowApp(app="living_city")),
            ("eink-792x272", ShowApp(app="weather")),
            ("lcd-800x480", ShowApp(app="time_progress")),
        ):
            display = await hub.devices.create_virtual(profile, profile)
            await hub.devices.update(
                display.id, name=None, group=None, settings=None, assignment=assignment
            )
            targets.append(display)
        await settle(80)
        paper = next(s for s in hub.engine.sessions() if s.key.profile == RenderProfile.EINK)
        for hour in range(1, 25):
            prior = [t.frames.value for t in targets]
            for _ in range(3600 // step):
                await clock.advance(step)
            await settle(80)
            expected = "weather" if hour == 9 else "clock"
            assert [t.app for t in targets] == [expected, "living_city", "weather", "time_progress"]
            for target, last in zip(targets, prior, strict=True):
                assert target.frames.value > last, (hour, target.id)
                assert target.latest
                assert not target.latest.error
                assert target.latest.app_id == target.app
                assert target.app
                assert hub.engine.health(target.app).status == "ok"
            sessions = len(hub.engine.sessions())
            assert len(targets) <= sessions <= len(targets) + 1
            assert len(hub.providers.statuses()) == 1
            rows.append(
                (
                    hour,
                    sum(t.frames.value for t in targets),
                    sessions,
                    len(asyncio.all_tasks()),
                    process.memory_info().rss,
                    paper.renders,
                )
            )
        # Minute boundaries plus data-change and initial attachment wakes.
        assert paper.renders < 2 * 24 * 60
    finally:
        await hub.stop()
    await settle()
    assert not hub.engine.sessions()
    assert not clock.deadlines
    assert not asyncio.all_tasks() - before
    return rows


if __name__ == "__main__":
    started = time.perf_counter()
    with TemporaryDirectory(prefix="pixelhub-day-") as root:
        results = asyncio.run(exercise_day(Path(root), step=1))
        sys.stdout.write("hour,frames,sessions,tasks,rss_bytes,paper_renders\n")
        for sample in results:
            sys.stdout.write(",".join(map(str, sample)) + "\n")
        sys.stdout.write(f"Wall time {time.perf_counter() - started:.2f} s\n")
