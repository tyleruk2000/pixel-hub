from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from pixelhub.apps.forza import ForzaApp, ForzaConfig
from pixelhub.integrations.simbridge.protocol import MessageError, parse_message
from pixelhub.sdk import RenderProfile, UpdateContext
from tests.golden import assert_golden
from tests.simreplay import SimReplay


@pytest.mark.parametrize(
    ("field", "value"),
    [("rpm", float("nan")), ("speed_mps", -1), ("gear", 256), ("throttle", 1.5), ("position", 0)],
)
def test_forza_telemetry_limits(field: str, value: float) -> None:
    data = {"speed_mps": 30, "rpm": 7500, "gear": 3, "lap": 1, "throttle": 0.2, "brake": 0}
    data[field] = value
    envelope = {"v": 1, "sim": "forza", "kind": "telemetry", "t": 0, "seq": 1, "data": data}
    with pytest.raises(MessageError, match=field):
        parse_message(envelope)


@pytest.mark.parametrize(
    ("width", "height", "profile"),
    [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (800, 480, RenderProfile.COLOUR),
        (240, 536, RenderProfile.COLOUR),
        (792, 272, RenderProfile.EINK),
        (272, 792, RenderProfile.EINK),
    ],
)
async def test_race_and_stale(
    width: int, height: int, profile: RenderProfile, tmp_path: Path
) -> None:
    app = ForzaApp(ForzaConfig())
    replay = SimReplay(app, "forza")
    await replay.start()
    await replay.run_to(12)
    assert app.state()["simulated"]
    assert app.state()["running"]
    for status in ["race", "stale"]:
        if status == "stale":
            replay.tester.now += timedelta(seconds=6)
            await app.update(UpdateContext(replay.tester.now, lambda: None))
            assert not app.state()["running"]
            assert app.state()["speed_mps"] is None
        image = replay.tester.render(width, height, profile=profile).image
        assert_golden(image, f"forza_{status}_{width}x{height}", tmp_path)
    await app.stop()
