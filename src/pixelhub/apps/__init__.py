"""Built-in apps, listed explicitly so discovery is predictable."""

from typing import Any

from pixelhub.apps.aircraft import AircraftApp
from pixelhub.apps.clock import ClockApp
from pixelhub.apps.f1 import F1App
from pixelhub.apps.hfconditions import HfConditionsApp
from pixelhub.apps.metar import MetarApp
from pixelhub.apps.satellites import SatellitesApp
from pixelhub.apps.testpattern import TestPatternApp
from pixelhub.apps.weather import WeatherApp
from pixelhub.sdk import AppPlugin

BUILTIN_APPS: tuple[type[AppPlugin[Any]], ...] = (
    ClockApp,
    WeatherApp,
    MetarApp,
    AircraftApp,
    HfConditionsApp,
    SatellitesApp,
    F1App,
    TestPatternApp,
)
