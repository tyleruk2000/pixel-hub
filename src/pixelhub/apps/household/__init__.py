"""Local shopping list, repeating bin schedules and a manual spending limit."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from pixelhub.apps.household import screens
from pixelhub.apps.native import PROFILES, MinutePage
from pixelhub.sdk import (
    ActionError,
    AppAction,
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    RenderContext,
    UpdateContext,
)

MAX_ITEMS = 30
MAX_NAME = 36
MAX_AMOUNT = 9999999.99


class HouseholdConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    view: Literal["shopping", "bins", "budget"] = Field(
        default="shopping", description="Only the selected view appears on this display."
    )
    shopping_list: str = Field(
        default="",
        max_length=1200,
        description="Separate up to 30 items with commas. Add quantities to the names.",
    )
    bin_name: str = Field(default="Bins", min_length=1, max_length=24)
    first_collection: date | None = Field(
        default=None, description="Any known collection day, YYYY-MM-DD. Leave empty to skip."
    )
    every_weeks: int = Field(default=1, ge=1, le=52, title="Repeat every (weeks)")
    second_bin_name: str = Field(default="Recycling", min_length=1, max_length=24)
    second_collection: date | None = Field(
        default=None,
        description="A known date for the second bin, YYYY-MM-DD. Leave empty to skip.",
    )
    second_every_weeks: int = Field(
        default=1, ge=1, le=52, title="Second bin repeats every (weeks)"
    )
    budget: float | None = Field(
        default=None,
        gt=0,
        le=MAX_AMOUNT,
        description="Manual spending limit. Enter up to two decimal places.",
    )
    spent: float | None = Field(
        default=None,
        ge=0,
        le=MAX_AMOUNT,
        description="Total spent so far. Update manually for each period.",
    )
    currency: str = Field(
        default="",
        pattern="^([a-zA-Z]{3})?$",
        description="Optional three-letter currency code, e.g. GBP.",
    )

    @field_validator("budget", "spent", "first_collection", "second_collection", mode="before")
    @classmethod
    def _optional(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("Enter a date or number")  # noqa: TRY004 - Pydantic validation
        return None if value == "" else value

    @field_validator("budget", "spent")
    @classmethod
    def _money(cls, value: float | None) -> float | None:
        if value is not None and Decimal(str(value)) % Decimal("0.01"):
            raise ValueError("Use at most two decimal places")
        return value

    @field_validator("shopping_list")
    @classmethod
    def _items(cls, value: str) -> str:
        entries = [part.strip() for part in value.split(",") if part.strip()]
        if len(entries) > MAX_ITEMS or any(len(item) > MAX_NAME for item in entries):
            raise ValueError("Enter up to 30 items, each up to 36 characters")
        if len({item.casefold() for item in entries}) != len(entries):
            raise ValueError("Use a quantity for repeat items, e.g. 2 loaves")
        return ", ".join(entries)


def _collections(config: HouseholdConfig, today: date) -> list[screens.Collection]:
    entries = []
    for name, start, weeks in [
        (config.bin_name, config.first_collection, config.every_weeks),
        (config.second_bin_name, config.second_collection, config.second_every_weeks),
    ]:
        if start is None:
            continue
        remaining = (start - today).days
        if remaining < 0:
            remaining %= 7 * weeks
        entries.append(screens.Collection(name, today + timedelta(days=remaining), remaining))
    return sorted(entries, key=lambda entry: entry.days)


class HouseholdApp(MinutePage[HouseholdConfig]):
    manifest = AppManifest(
        id="household",
        name="Household",
        author="PixelHub",
        version="1.0.0",
        description="Check off groceries, see upcoming bin days or track a spending limit.",
        category=AppCategory.UTILITIES,
        profiles=PROFILES,
        min_width=64,
        min_height=32,
        icon_art=("...#...", "..###..", ".##.##.", "##...##", ".#.#.#.", ".#.#.#.", ".#####."),
        frame_interval=60,
        refresh_interval=60,
        actions=(
            AppAction(id="previous", label="Previous item", when="can_move", input="previous"),
            AppAction(id="next", label="Next item", when="can_move", input="next"),
            AppAction(id="check", label="Check off", when="can_check", input="select"),
            AppAction(id="uncheck", label="Uncheck", when="can_uncheck", input="select"),
            AppAction(id="reset", label="Uncheck all", when="can_reset"),
        ),
    )
    Config = HouseholdConfig

    def __init__(self, config: HouseholdConfig) -> None:
        super().__init__(config)
        self._items = config.shopping_list.split(", ") if config.shopping_list else []
        self._checked: set[str] = set()
        self._index = 0
        self._collections: list[screens.Collection] = []
        self._balance = (
            None
            if config.budget is None or config.spent is None
            else float(Decimal(str(config.budget)) - Decimal(str(config.spent)))
        )

    @property
    def selected(self) -> str | None:
        return self._items[self._index] if self._items else None

    async def start(self, ctx: AppContext) -> None:
        if self.config.view != "shopping":
            return
        saved = ctx.storage.get("shopping")
        if isinstance(saved, dict):
            done = saved.get("checked")
            selected = saved.get("selected")
            keys = (
                {item.casefold() for item in done if isinstance(item, str)}
                if isinstance(done, list)
                else set()
            )
            self._checked = {item for item in self._items if item.casefold() in keys}
            if isinstance(selected, str):
                self._index = next(
                    (
                        i
                        for i, item in enumerate(self._items)
                        if item.casefold() == selected.casefold()
                    ),
                    0,
                )
            self._save(ctx)

    def _save(self, ctx: AppContext) -> None:
        checked: list[JsonValue] = [*sorted(self._checked)]
        ctx.storage.set("shopping", {"selected": self.selected, "checked": checked})

    async def on_action(self, action_id: str, ctx: AppContext) -> None:
        action = self.manifest.action(action_id)
        item = self.selected
        if not item or action is None or not action.available(self.state()):
            raise ActionError("Unavailable shopping action")
        if action_id == "check":
            self._checked.add(item)
        elif action_id == "uncheck":
            self._checked.remove(item)
        elif action_id == "reset":
            self._checked.clear()
        else:
            delta = 1 if action_id == "next" else -1
            self._index = (self._index + delta) % len(self._items)
        self._save(ctx)

    async def update(self, ctx: UpdateContext) -> None:
        if self.config.view == "bins":
            self._collections = _collections(self.config, ctx.preferences.localize(ctx.now).date())

    def state(self) -> dict[str, Any]:
        view = self.config.view
        if view == "bins":
            return {
                "view": view,
                "configured": bool(self._collections),
                "collections": [
                    {"name": e.name, "date": e.day.isoformat(), "days": e.days}
                    for e in self._collections
                ],
            }
        if view == "budget":
            return {
                "view": view,
                "configured": self._balance is not None,
                "budget": self.config.budget,
                "spent": self.config.spent,
                "balance": self._balance,
                "fraction_spent": self.config.spent / self.config.budget
                if self.config.spent is not None and self.config.budget
                else None,
                "currency": self.config.currency.upper() or None,
            }
        return {
            "view": view,
            "configured": bool(self._items),
            "items": list(self._items),
            "checked": [item for item in self._items if item in self._checked],
            "selected": self.selected,
            "remaining": len(self._items) - len(self._checked),
            "can_move": len(self._items) > 1,
            "can_check": bool(self.selected and self.selected not in self._checked),
            "can_uncheck": self.selected in self._checked,
            "can_reset": bool(self._checked),
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        config = self.config
        if config.view == "bins":
            entries = _collections(config, ctx.preferences.localize(ctx.now).date())
            screens.bins(canvas, ctx, entries)
        elif config.view == "budget":
            screens.budget(
                canvas,
                ctx,
                config.budget,
                config.spent,
                self._balance,
                currency=config.currency.upper(),
            )
        else:
            screens.shopping(canvas, ctx, self._items, self._index, self._checked)
