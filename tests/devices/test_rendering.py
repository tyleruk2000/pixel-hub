"""Render profiles: native clock layouts, the matrix fallback and its tones (goldens)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest
from PIL import Image

from pixelhub.apps.clock import ClockApp, ClockConfig
from pixelhub.apps.message import MessageApp, MessageConfig
from pixelhub.apps.weather import WeatherApp, WeatherConfig
from pixelhub.engine import DisplayView, convert_matrix_image, fallback_canvas
from pixelhub.engine.views import plan_view
from pixelhub.render import Canvas
from pixelhub.sdk import AppManifest, NoConfig, RenderContext, RenderProfile
from pixelhub.sdk.testing import AppTester, snapshot
from tests.fakes import FakeClock, RecordingSink, StaticApp, settle
from tests.golden import assert_golden
from tests.test_data_apps import LONDON, NOW, forecast
from tests.test_engine import make_engine

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

CLOCK_AT = datetime.fromisoformat("2026-11-28T21:47:38+00:00")
EINK = DisplayView(792, 272, RenderProfile.EINK, tone="mono", paper=True)
EINK_PORTRAIT = DisplayView(272, 792, RenderProfile.EINK, tone="mono", paper=True)
LCD = DisplayView(800, 480, RenderProfile.COLOUR)
AMOLED = DisplayView(240, 536, RenderProfile.COLOUR)


@pytest.mark.parametrize(
    ("size", "app_min", "expected"),
    [
        ((800, 480), (32, 16), (133, 80, 6)),
        ((792, 272), (32, 16), (198, 68, 4)),
        ((240, 536), (32, 16), (240, 536, 1)),
        ((480, 800), (32, 16), (160, 266, 3)),
        ((128, 64), (32, 16), (128, 64, 1)),
        ((64, 32), (32, 16), (64, 32, 1)),
        ((800, 480), (160, 80), (160, 96, 5)),
    ],
)
def test_fallback_canvas(
    size: tuple[int, int], app_min: tuple[int, int], expected: tuple[int, int, int]
) -> None:
    assert fallback_canvas(*size, *app_min) == expected


def test_plan_native_or_fallback() -> None:
    native = plan_view(EINK, (RenderProfile.MATRIX, RenderProfile.EINK), (32, 16))
    assert (native.width, native.profile, native.convert) == (792, RenderProfile.EINK, False)
    fallback = plan_view(EINK, (RenderProfile.MATRIX,), (32, 16))
    assert (fallback.width, fallback.height, fallback.scale) == (198, 68, 4)
    assert fallback.profile is RenderProfile.MATRIX
    assert fallback.convert
    matrix = plan_view(DisplayView(128, 64, RenderProfile.MATRIX), (RenderProfile.MATRIX,), (8, 8))
    assert not matrix.convert
    oled = plan_view(
        DisplayView(128, 64, RenderProfile.MATRIX, tone="mono"), (RenderProfile.MATRIX,), (8, 8)
    )
    assert oled.convert
    assert oled.scale == 1


def test_paper_tone_makes_lit_pixels_ink() -> None:
    art = Image.new("RGB", (4, 1))
    art.putdata([(0, 0, 0), (255, 176, 0), (40, 28, 0), (8, 8, 8)])  # off, amber, dim amber, glow
    paper = convert_matrix_image(
        art, DisplayView(4, 1, RenderProfile.EINK, tone="mono", paper=True), 1
    )
    assert list(paper.get_flattened_data()) == [
        (255, 255, 255),
        (0, 0, 0),
        (0, 0, 0),
        (255, 255, 255),
    ]
    lit = convert_matrix_image(art, DisplayView(4, 1, RenderProfile.MATRIX, tone="mono"), 1)
    assert list(lit.get_flattened_data()) == [
        (0, 0, 0),
        (255, 255, 255),
        (255, 255, 255),
        (0, 0, 0),
    ]
    grey = convert_matrix_image(
        art, DisplayView(4, 1, RenderProfile.EINK, tone="gray", paper=True), 1
    )
    levels = list(grey.convert("L").tobytes())
    assert levels[0] == 255
    assert levels[1] == 0
    assert 0 < levels[2] < 255


def test_dither_turns_grey_into_a_pattern() -> None:
    ramp = Image.new("RGB", (8, 8), (40, 40, 40))
    view = DisplayView(8, 8, RenderProfile.EINK, tone="mono", paper=True, dither=True)
    out = convert_matrix_image(ramp, view, 1).convert("L")
    assert set(out.get_flattened_data()) == {0, 255}


async def _matrix(
    app: Any, width: int, height: int, data: Mapping[str, object], at: datetime
) -> Canvas:
    tester = AppTester(app, now=at, preferences=LONDON, data=data)
    await tester.start()
    return tester.render(width, height, now=at)


@pytest.mark.parametrize(("name", "view"), [("eink_792x272", EINK), ("lcd_800x480", LCD)])
async def test_weather_fallback_goldens(tmp_path: Path, name: str, view: DisplayView) -> None:
    """Weather's matrix layout through the fallback, as an app without native layouts
    (weather has its own now; see test_hires_apps)."""
    plan = plan_view(
        view,
        (RenderProfile.MATRIX,),
        (WeatherApp.manifest.min_width, WeatherApp.manifest.min_height),
    )
    data = {"open-meteo": snapshot(forecast(), NOW - timedelta(minutes=5))}
    canvas = await _matrix(
        WeatherApp(WeatherConfig()), plan.width, plan.height, data, NOW + timedelta(seconds=24)
    )
    image = convert_matrix_image(canvas.image, view, plan.scale)
    assert image.size == (view.width, view.height)
    assert_golden(image, f"fallback_weather_{name}", tmp_path)


async def test_clock_fallback_golden(tmp_path: Path) -> None:
    """The clock's matrix layout on e-paper, as an app without a native layout would look."""
    width, height, scale = fallback_canvas(792, 272, 32, 16)
    canvas = await _matrix(ClockApp(ClockConfig()), width, height, {}, CLOCK_AT)
    assert_golden(
        convert_matrix_image(canvas.image, EINK, scale), "fallback_clock_eink_792x272", tmp_path
    )


@pytest.mark.parametrize(
    ("name", "view"),
    [
        ("eink_792x272", EINK),
        ("eink_272x792", EINK_PORTRAIT),
        ("colour_800x480", LCD),
        ("colour_240x536", AMOLED),
    ],
)
def test_clock_native_goldens(tmp_path: Path, name: str, view: DisplayView) -> None:
    canvas = Canvas(view.width, view.height)
    ctx = RenderContext(
        CLOCK_AT, view.width, view.height, 100, lambda: None, LONDON, profile=view.profile
    )
    ClockApp(ClockConfig()).render(canvas, ctx)
    if view.profile is RenderProfile.EINK:
        assert set(canvas.image.convert("L").get_flattened_data()) <= {0, 255}  # crisp 1-bit type
    assert_golden(canvas.image, f"clock_{name}", tmp_path)


def test_clock_next_change() -> None:
    app = ClockApp(ClockConfig())

    def at(profile: RenderProfile) -> datetime | None:
        return app.next_change(RenderContext(CLOCK_AT, 10, 10, 100, lambda: None, profile=profile))

    assert at(RenderProfile.EINK) == datetime.fromisoformat("2026-11-28T21:48:00+00:00")
    assert at(RenderProfile.MATRIX) == datetime.fromisoformat("2026-11-28T21:47:39+00:00")


def test_manifest_requires_the_matrix_profile() -> None:
    with pytest.raises(ValueError, match="matrix"):
        AppManifest(id="x-app", name="X", version="1.0.0", profiles=(RenderProfile.EINK,))


async def test_engine_attach_view_shares_the_matrix_session() -> None:
    clock = FakeClock()
    engine = make_engine(
        ClockApp(ClockConfig()), MessageApp(MessageConfig()), StaticApp(NoConfig()), clock=clock
    )
    paper, matrix = RecordingSink(), RecordingSink()
    first = engine.attach_view("clock", EINK, paper)
    second = engine.attach("clock", 128, 64, matrix)
    await settle()
    assert first.key.profile is RenderProfile.EINK
    assert first.key.width == 792
    assert paper.frames[-1].width == 792
    native = engine.attach_view("message", LCD, RecordingSink())
    assert (native.key.width, native.key.height, native.key.profile) == (
        800,
        480,
        RenderProfile.COLOUR,
    )
    fallback_sink = RecordingSink()
    fallback = engine.attach_view("static", LCD, fallback_sink)
    await settle()
    assert (fallback.key.width, fallback.key.height, fallback.key.profile) == (
        133,
        80,
        RenderProfile.MATRIX,
    )
    assert (fallback_sink.frames[-1].width, fallback_sink.frames[-1].height) == (800, 480)
    for attachment in (first, second, native, fallback):
        await engine.detach(attachment)
    await engine.shutdown()
