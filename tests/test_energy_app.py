"""Read-only metering contracts and the four directions around the energy bus."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from pixelhub.apps.energy import EnergyApp, EnergyConfig
from pixelhub.sdk import RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden
from tests.integrations.tiles_helpers import SourceTester

NOW = datetime(2026, 12, 18, 11, 24, tzinfo=UTC)


def sensor(value: object, unit: str = "W") -> dict[str, object]:
    return {"state": value, "attributes": {"unit_of_measurement": unit}}


async def test_ha_units_signs_and_malformed_values() -> None:
    app = EnergyApp(
        EnergyConfig(grid_entity="sensor.inverter", invert_grid=True, invert_battery=True)
    )
    tester = SourceTester(
        app,
        NOW,
        data={
            "ha:sensor.inverter": sensor("0.3", "kW"),
            "ha:sensor.battery_power": sensor("-250"),
            "ha:sensor.battery_state_of_charge": sensor("68", "%"),
            "ha:sensor.solar_power": sensor("1.6", "kW"),
            "ha:sensor.house_consumption": sensor("1", "kWh"),
        },
    )
    await tester.start()
    assert app.state() == {
        "source": "homeassistant",
        "simulated": False,
        "grid_w": -300,
        "battery_w": 250,
        "battery_percent": 68,
        "solar_w": 1600,
        "load_w": None,
    }
    for raw in ["unknown", "nan", True, "inf", -5, {}, None]:
        tester.set("ha:sensor.solar_power", sensor(raw))
        await app.update(UpdateContext(NOW, lambda: None))
        assert app.state()["solar_w"] is None
    tester.set("ha:sensor.battery_state_of_charge", sensor("101", "%"))
    tester.set("ha:sensor.inverter", sensor(0))
    await app.update(UpdateContext(NOW, lambda: None))
    assert app.state()["grid_w"] == 0
    assert app.state()["battery_percent"] is None
    await tester.stop()


async def test_victron_multiphase_all_or_unknown_and_expiry() -> None:
    prefix = "mqtt:N/abc/system/0/"
    data = {
        prefix + key: {"value": value}
        for key, value in {
            "Dc/Pv/Power": 1000,
            "Dc/Battery/Power": -100,
            "Dc/Battery/Soc": 40,
            "Ac/Grid/L1/Power": 60,
            "Ac/Grid/L2/Power": -20,
            "Ac/Grid/L3/Power": 0,
            "Ac/Consumption/L1/Power": 700,
            "Ac/Consumption/L2/Power": 440,
        }.items()
    }
    app = EnergyApp(EnergyConfig(source="victron", portal_id="abc", phases=3))
    tester = SourceTester(app, NOW, data=data)
    await tester.start()
    assert app.state() == {
        "source": "victron",
        "simulated": False,
        "grid_w": 40,
        "battery_w": -100,
        "battery_percent": 40,
        "solar_w": 1000,
        "load_w": None,
    }
    tester.set(prefix + "Ac/Consumption/L3/Power", {"value": 0})
    await app.update(UpdateContext(NOW, lambda: None))
    assert app.state()["load_w"] == 1140
    await app.update(UpdateContext(NOW + timedelta(days=1), lambda: None))
    assert app.state()["load_w"] is None
    assert app.state()["grid_w"] is None
    await tester.stop()


async def test_offline_and_global_simulation() -> None:
    with pytest.raises(ValidationError):
        EnergyConfig(source="victron", portal_id="+/xyz")
    with pytest.raises(ValidationError):
        EnergyConfig(source="victron")
    app = EnergyApp(EnergyConfig())
    await AppTester(app, NOW).start()
    assert app.state()["solar_w"] is None
    await app.stop()
    await SourceTester(
        app, NOW, data={"ha:sensor.solar_power": snapshot(0.2, NOW, simulated=True)}
    ).start()
    assert app.state()["simulated"]
    assert app.state()["solar_w"] > 0
    await app.stop()


@pytest.mark.parametrize(
    ("width", "height", "profile"),
    [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (296, 128, RenderProfile.EINK),
        (128, 296, RenderProfile.EINK),
        (792, 272, RenderProfile.EINK),
        (272, 792, RenderProfile.EINK),
        (800, 480, RenderProfile.COLOUR),
        (240, 536, RenderProfile.COLOUR),
    ],
)
async def test_golden(width: int, height: int, profile: RenderProfile, tmp_path: Path) -> None:
    tester = AppTester(EnergyApp(EnergyConfig(source="simulated")), NOW)
    await tester.start()
    image = tester.render(width, height, profile=profile).image
    if profile is RenderProfile.EINK:
        assert {color for _, color in image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
    assert_golden(image, f"energy_{width}x{height}_{profile.value}", tmp_path)
