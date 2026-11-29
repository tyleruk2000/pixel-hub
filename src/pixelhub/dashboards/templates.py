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
    StackChild,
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
        children: tuple[StackChild, ...] = (),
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
                children=children,
            )
        )
        return self

    def page(self) -> Page:
        return Page(id=self.id, name=self.name, rows=self.rows, widgets=tuple(self.widgets))


def _child(child_id: str, kind: str, app: str | None, **options: Any) -> StackChild:  # noqa: ANN401
    return StackChild(id=child_id, type=kind, app=app, options=options)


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
        .add("aircraft.radar", "aircraft", (0, 0, 5, 6))
        .add("aircraft.card", "aircraft", (5, 0, 4, 3))
        .add("metar.list", "metar", (9, 0, 3, 3), title="METAR")
        .add("aircraft.list", "aircraft", (5, 3, 7, 3), title="Overhead")
        .add("clock.world", None, (0, 6, 3, 2), zones=["UTC", "local"])
        .add("weather.now", "weather", (3, 6, 4, 2), variant="compact")
        .add("airport.board", "airport_board", (7, 6, 5, 2), board="arrivals", rows=3)
    )
    airport = (
        _Page("p2", "Airport")
        .add("airport.board", "airport_board", (0, 0, 6, 8), board="arrivals")
        .add("airport.board", "airport_board", (6, 0, 6, 8), board="departures")
    )
    track = (
        _Page("p3", "Track a flight")
        .add("aircraft.track", "aircraft", (0, 0, 12, 8))
    )
    return DashboardBody(
        name="Aviation", theme="oled", pages=(sky.page(), airport.page(), track.page())
    )


def radio_shack() -> DashboardBody:
    shack = (
        _Page("p1", "Shack")
        .add("clock.world", None, (0, 0, 4, 2), zones=["UTC", "local"])
        .add("hf.bands", "hf-conditions", (4, 0, 4, 4), title="HF conditions")
        .add("sat.pass", "satellites", (8, 0, 4, 4), title="Next pass")
        .add("sun.moon", "sun_moon", (0, 2, 4, 2))
        .add("sat.map", "satellites", (0, 4, 8, 4), title="Ground track")
        .add(
            "stack",
            None,
            (8, 4, 4, 4),
            title="Nets",
            interval_s=12,
            children=(
                _child("s1", "aprs.table", "aprs"),
                _child("s2", "mesh.table", "meshtastic"),
            ),
        )
    )
    maps = (
        _Page("p2", "Stations")
        .add("aprs.map", "aprs", (0, 0, 6, 8), title="APRS")
        .add("mesh.map", "meshtastic", (6, 0, 6, 8), title="Meshtastic")
    )
    return DashboardBody(name="Radio shack", theme="amber", pages=(shack.page(), maps.page()))


def race_day() -> DashboardBody:
    race = (
        _Page("p1", "Race")
        .add("f1.countdown", "f1", (0, 0, 5, 3))
        .add("clock.digital", "clock", (5, 0, 3, 3))
        .add("weather.now", "weather", (8, 0, 4, 3), variant="compact")
        .add("f1.leaderboard", "f1", (0, 3, 7, 5), title="Leaderboard")
        .add("f1.standings", "f1", (7, 3, 5, 5), title="Drivers")
    )
    return DashboardBody(name="Race day", pages=(race.page(),))


def morning() -> DashboardBody:
    morning_page = (
        _Page("p1", "Morning")
        .add("clock.digital", "clock", (0, 0, 5, 3), seconds=False)
        .add("weather.now", "weather", (5, 0, 4, 3))
        .add("countdown", "timers", (9, 0, 3, 3), title="Timer")
        .add("rail.board", "uk_rail", (0, 3, 7, 5), title="Departures")
        .add("tfl.status", "tfl", (7, 3, 5, 3), title="Lines")
        .add("weather.hourly", "weather", (7, 6, 5, 2), variant="rain")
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
        "Radar scope, the aircraft overhead, METAR, the airport board and a tracked flight.",
        ("aircraft", "airport_board", "metar", "weather"),
        aviation,
    ),
    Template(
        "radio",
        "Radio shack",
        "UTC, HF band conditions, satellite passes and ground track, APRS and Meshtastic.",
        ("hf-conditions", "satellites", "aprs", "meshtastic", "sun_moon"),
        radio_shack,
    ),
    Template(
        "race",
        "Race day",
        "Countdown to the next session, the leaderboard and the championship.",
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
