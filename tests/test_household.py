from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from pixelhub.apps.household import HouseholdApp, HouseholdConfig
from pixelhub.sdk import ActionError, AppStorage, Preferences, RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester
from tests.golden import assert_golden
from tests.test_hires_apps import assert_paper

NOW = datetime(2026, 12, 19, 14, 0, tzinfo=UTC)
PREFS = Preferences(timezone=ZoneInfo("Europe/London"))


async def test_shopping_actions_survive_restart_and_reordering() -> None:
    first = AppTester(
        HouseholdApp(HouseholdConfig(shopping_list=" Tea, bread, apples ")), NOW, PREFS
    )
    await first.start()
    await first.action("next")
    await first.action("check")
    assert first.app.state()["checked"] == ["bread"]
    assert first.app.state()["remaining"] == 2
    await first.stop()
    saved = AppStorage({k: v for k, v in first.storage.take_changes().items() if v})
    config = HouseholdConfig(shopping_list="Bread, Rice, Tea")
    second = AppTester(HouseholdApp(config), NOW, PREFS, storage=saved)
    await second.start()
    assert second.app.state()["checked"] == ["Bread"]
    assert second.app.state()["selected"] == "Bread"
    await second.action("uncheck")
    assert second.app.state()["remaining"] == 3
    await second.action("previous")
    assert second.app.state()["selected"] == "Tea"
    await second.action("check")
    await second.action("reset")
    assert second.app.state()["checked"] == []
    isolated = AppTester(HouseholdApp(config), NOW, PREFS)
    await isolated.start()
    assert isolated.app.state()["selected"] == "Bread"
    await second.stop()
    await isolated.stop()


async def test_collections_include_today_and_repeat_across_dst() -> None:
    config = HouseholdConfig(
        view="bins",
        first_collection=date(2026, 3, 22),
        every_weeks=1,
        second_collection=date(2026, 4, 2),
        second_bin_name="Garden",
    )
    start = datetime(2026, 3, 29, 22, 58, tzinfo=UTC)
    tester = AppTester(HouseholdApp(config), start, PREFS)
    await tester.start()
    assert tester.app.state()["collections"][0]["date"] == "2026-03-29"
    assert tester.app.state()["collections"][0]["days"] == 0
    await tester.app.update(UpdateContext(start + timedelta(minutes=3), lambda: None, PREFS))
    entries = tester.app.state()["collections"]
    assert entries[0] == {"name": "Garden", "date": "2026-04-02", "days": 3}
    assert entries[1]["date"] == "2026-04-05"
    await tester.stop()


@pytest.mark.parametrize(
    ("budget", "spent", "balance"),
    [(0.3, 0.1, 0.2), (100, 156.12, -56.12), (4, 0, 4), (10, 10, 0), (100, None, None)],
)
async def test_budget_is_manual_and_preserves_overspend(
    budget: float, spent: float | None, balance: float | None
) -> None:
    app = HouseholdApp(HouseholdConfig(view="budget", budget=budget, spent=spent))
    tester = AppTester(app, NOW, PREFS)
    await tester.start()
    assert app.state()["balance"] == balance
    assert app.state()["spent"] == spent
    assert tester.render(64, 32).image.getbbox()
    with pytest.raises(ActionError):
        await tester.action("check")
    await tester.stop()


@pytest.mark.parametrize(
    "bad",
    [
        {"shopping_list": "Milk, milk"},
        {"every_weeks": 0},
        {"budget": 0},
        {"budget": float("inf")},
        {"spent": -1},
        {"spent": 10.003},
        {"first_collection": "2026-02-31"},
    ],
)
def test_invalid_input(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        HouseholdConfig.model_validate(bad)


@pytest.mark.parametrize("view", ["shopping", "bins", "budget"])
async def test_empty_settings(view: str) -> None:
    tester = AppTester(HouseholdApp(HouseholdConfig.model_validate({"view": view})), NOW, PREFS)
    await tester.start()
    assert not tester.subscriptions
    assert not tester.app.state()["configured"]
    assert tester.render(64, 32).image.getbbox()
    assert_paper(tester.render(792, 272, profile=RenderProfile.EINK).image)
    await tester.stop()


@pytest.mark.parametrize(
    "config",
    [
        HouseholdConfig(shopping_list="Bread, Tomatoes, Pears, Coffee, Oats"),
        HouseholdConfig(
            view="bins",
            bin_name="Recycling",
            first_collection=date(2026, 12, 6),
            every_weeks=2,
            second_bin_name="Garden waste",
            second_collection=date(2026, 12, 24),
        ),
        HouseholdConfig(view="budget", currency="GBP", budget=430, spent=315.80),
    ],
)
async def test_household_layouts(config: HouseholdConfig, tmp_path: Path) -> None:
    tester = AppTester(HouseholdApp(config), NOW, PREFS)
    await tester.start()
    if config.view == "shopping":
        await tester.action("check")
        await tester.action("next")
    json.dumps(tester.app.state(), allow_nan=False)
    for w, h, profile in [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (800, 480, RenderProfile.COLOUR),
        (240, 536, RenderProfile.COLOUR),
        (792, 272, RenderProfile.EINK),
    ]:
        image = tester.render(w, h, profile=profile).image
        if profile is RenderProfile.EINK:
            assert_paper(image)
        assert_golden(image, f"household_{config.view}_{w}x{h}", tmp_path)
    await tester.stop()


async def test_budget_progress_over_limit_and_inactive_shopping_hidden() -> None:
    config = HouseholdConfig(view="budget", shopping_list="Secret", budget=80, spent=100)
    tester = AppTester(HouseholdApp(config), NOW, PREFS)
    await tester.start()
    state = tester.app.state()
    assert state["fraction_spent"] == 1.25
    assert "Secret" not in json.dumps(state)
    assert not any(action.available(state) for action in tester.app.manifest.actions)
    await tester.stop()


async def test_both_bins_due_on_compact_screen() -> None:
    config = HouseholdConfig(
        view="bins",
        bin_name="Food",
        first_collection=NOW.date(),
        second_bin_name="Garden",
        second_collection=NOW.date(),
    )
    tester = AppTester(HouseholdApp(config), NOW, PREFS)
    await tester.start()
    assert [entry["days"] for entry in tester.app.state()["collections"]] == [0, 0]
    assert tester.render(64, 32).image.getbbox()
    await tester.stop()


async def test_checkmarks_do_not_reappear_after_removing_items() -> None:
    first = HouseholdConfig(shopping_list="Bread, Milk")
    tester = AppTester(HouseholdApp(first), NOW, PREFS)
    await tester.start()
    await tester.action("check")
    await tester.stop()
    for config in (HouseholdConfig(shopping_list="Milk"), first):
        tester = AppTester(HouseholdApp(config), NOW, PREFS, storage=tester.storage)
        await tester.start()
        assert tester.app.state()["checked"] == []
        await tester.stop()
