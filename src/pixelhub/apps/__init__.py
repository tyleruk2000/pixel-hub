"""Built-in apps, listed explicitly so discovery is predictable."""

from typing import Any

from pixelhub.apps.aircraft import AircraftApp
from pixelhub.apps.animations import AnimationsApp
from pixelhub.apps.clock import ClockApp
from pixelhub.apps.countdown import CountdownApp
from pixelhub.apps.f1 import F1App
from pixelhub.apps.hfconditions import HfConditionsApp
from pixelhub.apps.message import MessageApp
from pixelhub.apps.metar import MetarApp
from pixelhub.apps.satellites import SatellitesApp
from pixelhub.apps.sun_moon import SunMoonApp
from pixelhub.apps.testpattern import TestPatternApp
from pixelhub.apps.timers import TimersApp
from pixelhub.apps.weather import WeatherApp
from pixelhub.apps.world_clocks import WorldClocksApp
from pixelhub.sdk import AppPlugin

BUILTIN_APPS: tuple[type[AppPlugin[Any]], ...] = (
    ClockApp,
    WorldClocksApp,
    CountdownApp,
    TimersApp,
    MessageApp,
    SunMoonApp,
    WeatherApp,
    MetarApp,
    AircraftApp,
    HfConditionsApp,
    SatellitesApp,
    F1App,
    AnimationsApp,
    TestPatternApp,
)
