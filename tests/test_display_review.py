"""Visual regressions found during the native display catalogue review."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from pixelhub.apps.radio_common import Fix
from pixelhub.apps.radio_hires import MapPoint, RadioPage, _map
from pixelhub.apps.world_clocks import WorldClocksApp, WorldClocksConfig, _style, city_times
from pixelhub.render import Canvas
from pixelhub.sdk import Preferences, Rect
from pixelhub.sdk.charts import Polar
from pixelhub.sdk.hires import Metrics, Style
from pixelhub.sdk.screen import LABEL


@pytest.mark.parametrize(("width", "height"), [(62, 24), (126, 46)])
def test_date_markers_have_a_gutter_before_the_hour(width: int, height: int) -> None:
    now = datetime(2026, 11, 28, 21, 47, tzinfo=UTC)
    app = WorldClocksApp(WorldClocksConfig())
    cities = city_times(app.config, now, Preferences(timezone=ZoneInfo("Europe/London")))
    compact = width == 62
    rows = [app._row(city, 24, compact=compact) for city in cities]
    if compact:
        assert [c.text for c in rows[-1]] == ["+1", "SYDNEY", "08:47"]
        return
    style = _style(rows, width, height)
    time_width = max(style.font.text_width(r[-1].text or "") for r in rows)
    assert style.columns[-1].width + style.gap - time_width >= style.font.text_width(" ")


def test_crowded_radio_map_keeps_unlabelled_stations_visible() -> None:
    style = Style.colour()
    rect = Rect(0, 0, 300, 240)
    plot = Polar.fit(rect, inset=Metrics.of(800, 480).gap)
    canvas = Canvas(800, 480, style.panel)
    points = (
        MapPoint(Fix(0, 0), "PRIMARY", LABEL, strong=True),
        MapPoint(Fix(10, 90), "SECONDARY", style.alert),
        MapPoint(Fix(10, 270), "THIRD", style.good),
    )
    page = RadioPage("", (), (), "", "", points, 50, ("25 km", "50 km"), True, "", (), "")
    _map(canvas, style, rect, page)
    for p in points:
        x, y = plot.xy(p.fix.bearing, p.fix.km / page.range_km)
        area = canvas.image.crop((round(x) - 2, round(y) - 2, round(x) + 2, round(y) + 2))
        assert area.getcolors() == [(16, p.colour)]
