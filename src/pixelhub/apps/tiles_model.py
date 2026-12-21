"""The dashboard tiles app's configuration and the per-tile reading it draws.

A page holds one to six tiles; each tile is bound to a source (MQTT topic, Home
Assistant entity, custom source) and reads a value from it with an extraction
expression (``pixelhub.sdk.extract``). Thresholds colour a tile green, amber or
red and can raise a ``tiles``/``threshold`` event.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from pixelhub.render import RGB, ColorValue
from pixelhub.sdk.data import DataState
from pixelhub.sdk.extract import check_expression
from pixelhub.sdk.sources import SourceRef

TileKind = Literal["value", "sparkline", "gauge", "ring", "indicator", "text", "pushed"]
"""``pushed`` reads a push key's document: value or text, unit, level colour, progress
bar, a short list, and its time to live (expired values draw as ``--``)."""
Level = Literal["none", "good", "caution", "alert"]
MAX_TILES = 6
MAX_PAGES = 6
HISTORY_POINTS = 48

GREEN: RGB = (40, 205, 90)
GREY: RGB = (75, 75, 75)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Thresholds(_Model):
    warn: float | None = Field(default=None, description="Amber from this value")
    alert: float | None = Field(default=None, description="Red from this value")
    direction: Literal["above", "below"] = Field(
        default="above", description="'above': high values are bad; 'below': low values are"
    )
    emit_event: bool = Field(default=False, description="Raise a tiles/threshold event on red")

    @model_validator(mode="after")
    def _order(self) -> Self:
        if self.warn is not None and self.alert is not None:
            wrong = self.warn > self.alert if self.direction == "above" else self.warn < self.alert
            if wrong:
                raise ValueError("the red threshold must lie beyond the amber one")
        return self

    @property
    def active(self) -> bool:
        return self.warn is not None or self.alert is not None

    def level(self, value: float | None) -> Level:
        if value is None or not self.active:
            return "none"

        def beyond(limit: float | None) -> bool:
            if limit is None:
                return False
            return value >= limit if self.direction == "above" else value <= limit

        if beyond(self.alert):
            return "alert"
        if beyond(self.warn):
            return "caution"
        return "good"


class Tile(_Model):
    label: str = Field(default="", max_length=16, description="Shown above the value")
    source: SourceRef
    expression: str = Field(
        default="",
        max_length=256,
        description="Which part of the value to show, e.g. 'value | round(1)'",
    )
    kind: TileKind = "value"
    unit: str = Field(default="", max_length=8)
    decimals: int | None = Field(default=None, ge=0, le=3, description="Round numbers")
    min: float = Field(
        default=0.0, allow_inf_nan=False, description="Gauge, ring and sparkline floor"
    )
    max: float = Field(
        default=100.0, allow_inf_nan=False, description="Gauge, ring and sparkline ceiling"
    )
    on_values: tuple[str, ...] = Field(
        default=("on", "true", "1", "open", "home", "yes", "online"),
        max_length=12,
        description="Indicator: values (case-insensitive) that count as on",
    )
    on_text: str = Field(default="ON", max_length=10)
    off_text: str = Field(default="OFF", max_length=10)
    on_color: ColorValue = GREEN
    off_color: ColorValue = GREY
    thresholds: Thresholds = Field(default_factory=Thresholds)
    history_minutes: int = Field(default=60, ge=5, le=24 * 60, description="Sparkline window")

    @field_validator("expression")
    @classmethod
    def _expression(cls, value: str) -> str:
        return check_expression(value)

    @model_validator(mode="after")
    def _range(self) -> Self:
        if self.max <= self.min:
            raise ValueError("max must be greater than min")
        return self


class TilePage(_Model):
    title: str = Field(default="DASHBOARD", max_length=16)
    tiles: tuple[Tile, ...] = Field(min_length=1, max_length=MAX_TILES)


class TilesConfig(_Model):
    pages: tuple[TilePage, ...] = Field(
        default=(), max_length=MAX_PAGES, description="Edited with the tile editor"
    )
    page_seconds: int = Field(default=10, ge=3, le=300, description="Seconds per page")


@dataclass(frozen=True, slots=True)
class Reading:
    """One tile, ready to draw: never an invented value (``text`` None draws ``--``)."""

    label: str
    kind: TileKind
    text: str | None
    unit: str
    number: float | None
    level: Level
    state: DataState
    on: bool | None
    fraction: float | None
    history: tuple[float | None, ...]
    simulated: bool
    color: RGB | None = None
    """Indicator colour (on or off colour); None elsewhere."""
