"""Starting dashboards built from the built-in apps (the editor offers them by name)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pixelhub.dashboards.model import (
    SYSTEM_SOURCE,
    DashboardBody,
    DisplayOptions,
    Page,
    Rect,
    Widget,
)

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True, slots=True)
class Template:
    id: str
    name: str
    description: str
    apps: tuple[str, ...]
    build: Callable[[], DashboardBody]


class _Page:
    """Collects widgets with sequential ids."""

    def __init__(self, page_id: str, name: str, rows: int = 8) -> None:
        self.id, self.name, self.rows = page_id, name, rows
        self.widgets: list[Widget] = []

    def add(
        self,
        kind: str,
        app: str | None,
        rect: tuple[int, int, int, int],
        *,
        title: str | None = None,
        **options: Any,  # noqa: ANN401 - JSON options
    ) -> _Page:
        x, y, w, h = rect
        self.widgets.append(
            Widget(
                id=f"w{self.id[1:]}{len(self.widgets) + 1}",
                type=kind,
                app=app,
                title=title,
                options=options,
                landscape=Rect(x=x, y=y, w=w, h=h),
            )
        )
        return self

    def page(self) -> Page:
        return Page(id=self.id, name=self.name, rows=self.rows, widgets=tuple(self.widgets))


def home() -> DashboardBody:
    main = (
        _Page("p1", "Home")
        .add("clock.digital", "clock", (0, 0, 4, 3), seconds=True)
        .add("weather.now", "weather", (4, 0, 5, 3))
        .add("sun.moon", "sun_moon", (9, 0, 3, 3))
        .add("weather.hourly", "weather", (0, 3, 8, 3), title="Next 24 hours")
        .add("clock.world", "world_clocks", (8, 3, 4, 3))
        .add("weather.days", "weather", (0, 6, 5, 2), title="Five days")
        .add("tiles.grid", "tiles", (5, 6, 4, 2), title="Home")
        .add("system.health", SYSTEM_SOURCE, (9, 6, 3, 2), title="PixelHub")
    )
    calm = (
        _Page("p2", "Calm")
        .add("clock.word", "clock", (0, 0, 7, 8))
        .add("clock.analog", "clock", (7, 0, 5, 4))
        .add("weather.now", "weather", (7, 4, 5, 4), variant="compact")
    )
    return DashboardBody(
        name="Home",
        display=DisplayOptions(rotate=False, dwell_s=60),
        pages=(main.page(), calm.page()),
    )


def aviation() -> DashboardBody:
    sky = (
        _Page("p1", "Sky")
        .add("frame", "aircraft", (0, 0, 7, 5), title="Overhead")
        .add("frame", "airport_board", (7, 0, 5, 5), title="Airport")
        .add("clock.world", None, (0, 5, 4, 3), zones=["UTC", "local"])
        .add("weather.now", "weather", (4, 5, 4, 3), variant="compact")
        .add("frame", "metar", (8, 5, 4, 3), title="METAR")
    )
    return DashboardBody(name="Aviation", theme="oled", pages=(sky.page(),))


def radio_shack() -> DashboardBody:
    shack = (
        _Page("p1", "Shack")
        .add("frame", "hf-conditions", (0, 0, 6, 5), title="HF conditions")
        .add("frame", "satellites", (6, 0, 6, 5), title="Satellites")
        .add("clock.world", None, (0, 5, 4, 3), zones=["UTC", "local"])
        .add("sun.moon", "sun_moon", (4, 5, 4, 3))
        .add("frame", "aprs", (8, 5, 4, 3), title="APRS")
    )
    return DashboardBody(name="Radio shack", theme="amber", pages=(shack.page(),))


def race_day() -> DashboardBody:
    race = (
        _Page("p1", "Race")
        .add("frame", "f1", (0, 0, 8, 5), title="Formula 1")
        .add("clock.digital", "clock", (8, 0, 4, 3))
        .add("weather.now", "weather", (8, 3, 4, 2), variant="compact")
        .add("weather.hourly", "weather", (0, 5, 8, 3), title="Track weather")
        .add("weather.days", "weather", (8, 5, 4, 3))
    )
    return DashboardBody(name="Race day", pages=(race.page(),))


def morning() -> DashboardBody:
    morning_page = (
        _Page("p1", "Morning")
        .add("clock.digital", "clock", (0, 0, 5, 3), seconds=False)
        .add("weather.now", "weather", (5, 0, 4, 3))
        .add("timer", "timers", (9, 0, 3, 3), title="Timer")
        .add("frame", "uk_rail", (0, 3, 7, 5), title="Departures")
        .add("weather.hourly", "weather", (7, 3, 5, 3), title="Today")
        .add("frame", "tfl", (7, 6, 5, 2), title="Lines")
    )
    return DashboardBody(name="Morning", theme="paper", pages=(morning_page.page(),))


def blank() -> DashboardBody:
    return DashboardBody(
        name="New dashboard",
        pages=(_Page("p1", "Page 1").add("clock.digital", "clock", (0, 0, 4, 3)).page(),),
    )


TEMPLATES: tuple[Template, ...] = (
    Template(
        "home",
        "Home",
        "Time, weather, sun and moon, world clocks and your Home Assistant or MQTT tiles.",
        ("clock", "weather", "sun_moon", "world_clocks", "tiles"),
        home,
    ),
    Template(
        "aviation",
        "Aviation",
        "The aircraft overhead, the airport board, METAR, UTC and the weather.",
        ("aircraft", "airport_board", "metar", "weather"),
        aviation,
    ),
    Template(
        "radio",
        "Radio shack",
        "HF band conditions, satellite passes, APRS, UTC, sun and moon.",
        ("hf-conditions", "satellites", "aprs", "sun_moon"),
        radio_shack,
    ),
    Template(
        "race",
        "Race day",
        "Formula 1 sessions and standings beside the clock and the track weather.",
        ("f1", "clock", "weather"),
        race_day,
    ),
    Template(
        "morning",
        "Morning",
        "The time, the weather, your train and line status, and a kitchen timer.",
        ("clock", "weather", "uk_rail", "tfl", "timers"),
        morning,
    ),
    Template("blank", "Blank", "One page with a clock.", ("clock",), blank),
)


def template(template_id: str) -> Template | None:
    return next((t for t in TEMPLATES if t.id == template_id), None)
