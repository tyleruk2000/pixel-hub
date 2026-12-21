"""Native e-paper and colour pages of the board and single-page apps (rail, airport,
sun & moon, HF, countdown, satellites): goldens per size and state, 1-bit paper, and
paper frames that hold still until ``next_change``."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.apps.airport_board import AirportBoardApp, AirportBoardConfig
from pixelhub.apps.airport_hires import runway_state, sentence
from pixelhub.apps.countdown import CountdownApp, CountdownConfig
from pixelhub.apps.countdown_hires import groups
from pixelhub.apps.hfconditions import HfConditionsApp, HfConfig
from pixelhub.apps.satellites import SatellitesApp
from pixelhub.apps.satellites_hires import until
from pixelhub.apps.sun_moon import SunMoonApp, SunMoonConfig
from pixelhub.apps.sun_moon_hires import next_step, paper_time
from pixelhub.apps.uk_rail import UkRailApp, UkRailConfig
from pixelhub.apps.uk_rail_hires import expected_cell
from pixelhub.providers.adsb import SimulatedTraffic
from pixelhub.providers.aerodatabox import SimulatedSchedule
from pixelhub.providers.raildata import Service, SimulatedBoard
from pixelhub.sdk import Preferences, RenderProfile
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden
from tests.test_airport_board import JFK_AT, airport, jfk_traffic
from tests.test_airport_board import NOON as AIRPORT_NOON
from tests.test_data_apps import LONDON, space
from tests.test_data_apps import NOW as SPACE_NOW
from tests.test_hires_apps import REFERENCE, TWO, assert_paper
from tests.test_satellites import CONFIG as SATELLITES
from tests.test_satellites import NOW as SAT_NOW
from tests.test_satellites import fresh, live_and_sim
from tests.test_uk_rail import AT as RAIL_AT
from tests.test_uk_rail import KEY, NOON, kgx

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from pixelhub.sdk import AppPlugin

    AfterNow = Callable[[], AppPlugin[Any]]


async def page(
    make: AfterNow,
    data: Mapping[str, object],
    at: datetime,
    name: str,
    *,
    prefs: Preferences = LONDON,
    secrets: Mapping[str, str] | None = None,
) -> Any:
    width, height, profile = REFERENCE[name]
    tester = AppTester(make(), now=at, preferences=prefs, data=data, secrets=secrets or {})
    await tester.start()
    image = tester.render(width, height, profile=profile).image
    if profile is RenderProfile.EINK:
        assert_paper(image)
    return image


async def still(
    make: AfterNow,
    data: Mapping[str, object],
    at: datetime,
    offsets: tuple[int, ...],
    *,
    secrets: Mapping[str, str] | None = None,
    prefs: Preferences = LONDON,
) -> tuple[int, datetime | None]:
    """How many distinct paper frames ``offsets`` seconds after ``at`` give, and the wake time."""
    tester = AppTester(make(), now=at, preferences=prefs, data=data, secrets=secrets or {})
    await tester.start()
    frames = {
        tester.render(
            792, 272, at + timedelta(seconds=s), profile=RenderProfile.EINK
        ).image.tobytes()
        for s in offsets
    }
    wake = tester.app.next_change(tester.render_context(792, 272, at, profile=RenderProfile.EINK))
    return len(frames), wake


# -- UK rail ----------------------------------------------------------------------------------


def rail() -> UkRailApp:
    return UkRailApp(UkRailConfig(stations=["KGX"]))


@pytest.mark.parametrize("name", sorted(REFERENCE))
async def test_rail_board(tmp_path: Path, name: str) -> None:
    image = await page(rail, {"raildata-ldb": snapshot(kgx(), RAIL_AT)}, RAIL_AT, name, secrets=KEY)
    assert_golden(image, f"hires_rail_{name}", tmp_path)


@pytest.mark.parametrize("name", TWO)
@pytest.mark.parametrize("state", ["sim", "waiting", "stale"])
async def test_rail_states(tmp_path: Path, state: str, name: str) -> None:
    at = RAIL_AT
    data: dict[str, object] = {"raildata-ldb": None}
    if state == "sim":
        at = NOON
        data = {
            "raildata-ldb": snapshot(
                SimulatedBoard("KGX", "departures").sample(NOON), NOON, simulated=True
            )
        }
    elif state == "stale":
        data = {
            "raildata-ldb": snapshot(
                kgx(), RAIL_AT - timedelta(minutes=30), stale_after=timedelta(minutes=5)
            )
        }
    image = await page(rail, data, at, name, secrets=KEY)
    assert_golden(image, f"hires_rail_{state}_{name}", tmp_path)


async def test_rail_paper_holds_within_the_minute() -> None:
    count, wake = await still(
        rail, {"raildata-ldb": snapshot(kgx(), RAIL_AT)}, RAIL_AT, (0, 20, 59), secrets=KEY
    )
    assert count == 1
    assert wake == RAIL_AT + timedelta(minutes=1)


def test_rail_expected_column() -> None:
    def cell(estimate: str, *, cancelled: bool = False) -> tuple[str | None, str]:
        c = expected_cell(
            Service(scheduled="14:03", estimate=estimate, place="LEEDS", cancelled=cancelled)
        )
        return c.text, c.emphasis

    assert cell("On time") == ("On time", "good")
    assert cell("14:12") == ("14:12", "caution")
    assert cell("Delayed") == ("Delayed", "caution")
    assert cell("", cancelled=True) == ("Cancelled", "inverse")


# -- airport ------------------------------------------------------------------------------------


def live_board(view: str = "board") -> Callable[[], AirportBoardApp]:
    return lambda: AirportBoardApp(AirportBoardConfig(airport="KJFK", view=view))


@pytest.mark.parametrize("name", sorted(REFERENCE))
async def test_airport_runway(tmp_path: Path, name: str) -> None:
    image = await page(
        live_board("runway"),
        {"adsb-lol": snapshot(jfk_traffic(), JFK_AT)},
        JFK_AT,
        name,
        prefs=Preferences(),
    )
    assert_golden(image, f"hires_airport_runway_{name}", tmp_path)


@pytest.mark.parametrize("name", TWO)
async def test_airport_live_board(tmp_path: Path, name: str) -> None:
    image = await page(
        live_board(),
        {"adsb-lol": snapshot(jfk_traffic(), JFK_AT)},
        JFK_AT,
        name,
        prefs=Preferences(),
    )
    assert_golden(image, f"hires_airport_live_{name}", tmp_path)


@pytest.mark.parametrize("name", sorted(REFERENCE))
async def test_airport_scheduled_board(tmp_path: Path, name: str) -> None:
    sched = SimulatedSchedule(airport("EGLL")).sample(AIRPORT_NOON)
    sim = SimulatedTraffic(51.4707, -0.4599).sample(AIRPORT_NOON)
    data = {
        "aerodatabox": snapshot(sched, AIRPORT_NOON, simulated=True),
        "adsb-lol": snapshot(sim, AIRPORT_NOON, simulated=True),
    }

    def make() -> AirportBoardApp:
        return AirportBoardApp(AirportBoardConfig(schedule_source="aerodatabox-paid"))

    image = await page(
        make, data, AIRPORT_NOON, name, prefs=Preferences(), secrets={"aerodatabox_api_key": "k"}
    )
    assert_golden(image, f"hires_airport_sched_{name}", tmp_path)


@pytest.mark.parametrize("name", TWO)
async def test_airport_waiting(tmp_path: Path, name: str) -> None:
    image = await page(live_board("runway"), {"adsb-lol": None}, JFK_AT, name, prefs=Preferences())
    assert_golden(image, f"hires_airport_waiting_{name}", tmp_path)


async def test_airport_paper_holds_and_runway_words() -> None:
    count, wake = await still(
        live_board("runway"),
        {"adsb-lol": snapshot(jfk_traffic(), JFK_AT)},
        JFK_AT,
        (0, 30),
        prefs=Preferences(),
    )
    assert count == 1
    assert wake is not None
    assert runway_state(None).words == "No data"
    assert sentence("GATE C28") == "Gate C28"
    assert sentence("DLY 12:45") == "Dly 12:45"


# -- sun & moon, HF, countdown, satellites -----------------------------------------------------

SUN_AT = datetime(2026, 11, 29, 14, 7, tzinfo=UTC)


@pytest.mark.parametrize("name", sorted(REFERENCE))
async def test_sun_moon(tmp_path: Path, name: str) -> None:
    image = await page(lambda: SunMoonApp(SunMoonConfig()), {}, SUN_AT, name)
    assert_golden(image, f"hires_sun_moon_{name}", tmp_path)


async def test_sun_moon_without_location_and_paper_steps(tmp_path: Path) -> None:
    image = await page(
        lambda: SunMoonApp(SunMoonConfig()), {}, SUN_AT, "eink_792x272", prefs=Preferences()
    )
    assert_golden(image, "hires_sun_moon_noloc_eink_792x272", tmp_path)
    count, wake = await still(
        lambda: SunMoonApp(SunMoonConfig()),
        {},
        datetime(2026, 11, 29, 14, 0, tzinfo=UTC),
        (0, 120, 599),
    )
    assert count == 1
    assert wake == datetime(2026, 11, 29, 14, 10, tzinfo=UTC)
    assert paper_time(SUN_AT) == datetime(2026, 11, 29, 14, 0, tzinfo=UTC)
    assert next_step(SUN_AT) == datetime(2026, 11, 29, 14, 10, tzinfo=UTC)


def hf() -> HfConditionsApp:
    return HfConditionsApp(HfConfig(callsign="m0abc"))


@pytest.mark.parametrize("name", sorted(REFERENCE))
async def test_hf(tmp_path: Path, name: str) -> None:
    data = {"noaa-swpc": snapshot(space(), SPACE_NOW - timedelta(minutes=3))}
    image = await page(hf, data, SPACE_NOW, name)
    assert_golden(image, f"hires_hf_{name}", tmp_path)


@pytest.mark.parametrize("name", TWO)
async def test_hf_waiting(tmp_path: Path, name: str) -> None:
    image = await page(hf, {"noaa-swpc": None}, SPACE_NOW, name)
    assert_golden(image, f"hires_hf_waiting_{name}", tmp_path)


def countdown(display: str = "full") -> Callable[[], CountdownApp]:
    config = CountdownConfig(
        event_1="CHRISTMAS",
        at_1="2026-12-25",
        event_2="New Year",
        at_2="2027-01-01",
        event_3="LAUNCH",
        at_3="2026-11-20 09:00",
        display=display,
    )
    return lambda: CountdownApp(config)


COUNT_AT = datetime(2026, 11, 29, 14, 7, 31, tzinfo=UTC)


@pytest.mark.parametrize("name", sorted(REFERENCE))
async def test_countdown(tmp_path: Path, name: str) -> None:
    image = await page(countdown(), {}, COUNT_AT, name)
    assert_golden(image, f"hires_countdown_{name}", tmp_path)


@pytest.mark.parametrize("name", TWO)
async def test_countdown_empty(tmp_path: Path, name: str) -> None:
    image = await page(lambda: CountdownApp(CountdownConfig()), {}, COUNT_AT, name)
    assert_golden(image, f"hires_countdown_empty_{name}", tmp_path)


async def test_countdown_paper_changes_by_the_minute_or_the_day() -> None:
    start = datetime(2026, 11, 29, 14, 7, 0, 500, tzinfo=UTC)
    count, wake = await still(countdown(), {}, start, (0, 25, 59))
    assert count == 1
    assert wake == datetime(2026, 11, 29, 14, 8, tzinfo=UTC)
    count, wake = await still(countdown("days"), {}, start, (0, 3600, 7200))
    assert count == 1
    assert wake == datetime(2026, 11, 30, 0, 0, tzinfo=UTC)  # London is on GMT in November


def test_countdown_groups_round_up_on_paper() -> None:
    from pixelhub.apps.countdown import read, targets  # noqa: PLC0415

    config = CountdownConfig(event_1="X", at_1="2026-11-29 15:00")
    (target,) = targets(config, UTC)
    reading = read(target, datetime(2026, 11, 29, 14, 7, 31, tzinfo=UTC))
    assert groups(reading, days_only=False, seconds=False) == [("00", "hours"), ("53", "minutes")]
    assert groups(reading, days_only=False, seconds=True)[-1] == ("29", "seconds")
    assert groups(reading, days_only=True, seconds=False) == [("0", "days")]


def satellites() -> SatellitesApp:
    return SatellitesApp(SATELLITES)


def sat_data() -> dict[str, object]:
    return {"celestrak": fresh(live_and_sim(SAT_NOW), SAT_NOW - timedelta(hours=2))}


@pytest.mark.parametrize("name", sorted(REFERENCE))
async def test_satellites(tmp_path: Path, name: str) -> None:
    image = await page(satellites, sat_data(), SAT_NOW, name)
    assert_golden(image, f"hires_satellites_{name}", tmp_path)


@pytest.mark.parametrize("name", TWO)
async def test_satellites_waiting(tmp_path: Path, name: str) -> None:
    image = await page(satellites, {"celestrak": None}, SAT_NOW, name)
    assert_golden(image, f"hires_satellites_waiting_{name}", tmp_path)


async def test_satellites_paper_holds_within_the_minute() -> None:
    count, wake = await still(satellites, sat_data(), SAT_NOW, (0, 15, 59))
    assert count == 1
    assert wake == SAT_NOW + timedelta(minutes=1)
    assert until(3725, paper=True) == "1 h 03 min"
    assert until(125, paper=True) == "3 min"  # rounded up: never early
    assert until(125, paper=False) == "2:05"
    assert until(90000, paper=False) == "1 d 1 h"
