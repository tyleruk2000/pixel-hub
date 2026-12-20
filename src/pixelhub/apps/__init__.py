"""Built-in apps, listed explicitly so discovery is predictable."""

from typing import Any

from pixelhub.apps.agenda import AgendaApp
from pixelhub.apps.ai_usage import AIUsageApp
from pixelhub.apps.air_quality import AirQualityApp
from pixelhub.apps.aircraft import AircraftApp
from pixelhub.apps.airport_board import AirportBoardApp
from pixelhub.apps.animations import AnimationsApp
from pixelhub.apps.aprs import AprsApp
from pixelhub.apps.clock import ClockApp
from pixelhub.apps.countdown import CountdownApp
from pixelhub.apps.energy import EnergyApp
from pixelhub.apps.entertainment import GamingApp, MediaCentreApp, PcTelemetryApp
from pixelhub.apps.f1 import F1App
from pixelhub.apps.feed import FeedApp
from pixelhub.apps.fitness import FitnessApp
from pixelhub.apps.flightsim import FlightSimApp
from pixelhub.apps.forza import ForzaApp
from pixelhub.apps.gtfs import GtfsApp
from pixelhub.apps.hfconditions import HfConditionsApp
from pixelhub.apps.household import HouseholdApp
from pixelhub.apps.infrastructure import InfrastructureApp
from pixelhub.apps.iracing import IRacingApp
from pixelhub.apps.journey import JourneyApp
from pixelhub.apps.living_city import LivingCityApp
from pixelhub.apps.marine_radar import MarineRadarApp
from pixelhub.apps.markets import MarketsApp
from pixelhub.apps.meshcore import MeshCoreApp
from pixelhub.apps.meshtastic import MeshtasticApp
from pixelhub.apps.message import MessageApp
from pixelhub.apps.metar import MetarApp
from pixelhub.apps.mountains import MountainsApp
from pixelhub.apps.music import MusicApp
from pixelhub.apps.newspaper import NewspaperApp
from pixelhub.apps.pets import AquariumApp, PetsApp
from pixelhub.apps.pixel_studio import PixelStudioApp
from pixelhub.apps.radio_activity import RadioActivityApp
from pixelhub.apps.satellites import SatellitesApp
from pixelhub.apps.space import SpaceApp
from pixelhub.apps.sports import SportsApp
from pixelhub.apps.sun_moon import SunMoonApp
from pixelhub.apps.testpattern import TestPatternApp
from pixelhub.apps.tfl import TflApp
from pixelhub.apps.tiles import TilesApp
from pixelhub.apps.time_progress import TimeProgressApp
from pixelhub.apps.timers import TimersApp
from pixelhub.apps.uk_rail import UkRailApp
from pixelhub.apps.uptime import UptimeApp
from pixelhub.apps.valley import ValleyApp
from pixelhub.apps.wake import WakeApp
from pixelhub.apps.weather import WeatherApp
from pixelhub.apps.weather_radar import WeatherRadarApp
from pixelhub.apps.word_clock import WordClockApp
from pixelhub.apps.world_clocks import WorldClocksApp
from pixelhub.sdk import AppPlugin

BUILTIN_APPS: tuple[type[AppPlugin[Any]], ...] = (
    ClockApp,
    WorldClocksApp,
    WordClockApp,
    TimeProgressApp,
    AgendaApp,
    CountdownApp,
    TimersApp,
    MessageApp,
    SunMoonApp,
    WeatherApp,
    AirQualityApp,
    TilesApp,
    FeedApp,
    AIUsageApp,
    MarketsApp,
    MusicApp,
    RadioActivityApp,
    ForzaApp,
    FitnessApp,
    SpaceApp,
    MountainsApp,
    WakeApp,
    EnergyApp,
    InfrastructureApp,
    UptimeApp,
    MetarApp,
    AircraftApp,
    AirportBoardApp,
    HfConditionsApp,
    SatellitesApp,
    AprsApp,
    MeshtasticApp,
    MeshCoreApp,
    UkRailApp,
    TflApp,
    GtfsApp,
    F1App,
    IRacingApp,
    FlightSimApp,
    AnimationsApp,
    LivingCityApp,
    PetsApp,
    AquariumApp,
    PixelStudioApp,
    ValleyApp,
    NewspaperApp,
    JourneyApp,
    WeatherRadarApp,
    MarineRadarApp,
    SportsApp,
    GamingApp,
    PcTelemetryApp,
    MediaCentreApp,
    HouseholdApp,
    TestPatternApp,
)
