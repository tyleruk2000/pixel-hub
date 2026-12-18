"""Energy flow across four independently metered ports."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pixelhub.apps.energy.screens import draw
from pixelhub.apps.native import PROFILES, MinutePage
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    DataSubscription,
    RenderContext,
    UpdateContext,
)
from pixelhub.sdk.sources import (
    ENTITY_ID_PATTERN,
    HOME_ASSISTANT,
    MQTT,
    HomeAssistantRef,
    MqttRef,
    SourceRef,
)

if TYPE_CHECKING:
    from datetime import datetime
    from typing import Self

    from pydantic import JsonValue

Entity = Annotated[str, Field(pattern=ENTITY_ID_PATTERN, max_length=255)]
WATTS = {"mW": 0.001, "W": 1.0, "kW": 1000.0, "MW": 1_000_000.0}
MAX_PERCENT = 100


class EnergyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["homeassistant", "victron", "simulated"] = Field(
        default="homeassistant",
        description="Set up Home Assistant or MQTT in Settings. Choose simulated for a SIM demo.",
    )
    portal_id: str = Field(
        default="",
        pattern=r"^[A-Za-z0-9]{0,32}$",
        title="Victron portal ID",
        description="Use the same ID in Settings → MQTT for the Venus OS keepalive.",
    )
    phases: int = Field(
        default=1,
        ge=1,
        le=3,
        title="Victron AC phases",
        description="Sum L1 through this phase. All readings must be available.",
    )
    solar_entity: Entity = Field(default="sensor.solar_power", title="Home Assistant · solar power")
    load_entity: Entity = Field(
        default="sensor.house_consumption", title="Home Assistant · load power"
    )
    grid_entity: Entity = Field(default="sensor.grid_power", title="Home Assistant · grid power")
    battery_entity: Entity = Field(
        default="sensor.battery_power", title="Home Assistant · battery power"
    )
    charge_entity: Entity = Field(
        default="sensor.battery_state_of_charge", title="Home Assistant · battery charge (%)"
    )
    invert_grid: bool = Field(
        default=False, description="Home Assistant only. Enable if positive means export."
    )
    invert_battery: bool = Field(
        default=False, description="Home Assistant only. Enable if positive means discharge."
    )

    @model_validator(mode="after")
    def _portal(self) -> Self:
        if self.source == "victron" and not self.portal_id:
            raise ValueError("Enter a Victron portal ID.")
        return self

    def refs(self) -> dict[str, list[SourceRef]]:
        if self.source == "simulated":
            return {}
        if self.source == "homeassistant":
            return {
                key: [HomeAssistantRef(entity_id=value)]
                for key, value in {
                    "solar": self.solar_entity,
                    "load": self.load_entity,
                    "grid": self.grid_entity,
                    "battery": self.battery_entity,
                    "charge": self.charge_entity,
                }.items()
            }

        def topic(path: str) -> MqttRef:
            return MqttRef(topic=f"N/{self.portal_id}/system/0/{path}")

        return {
            "solar": [topic("Dc/Pv/Power")],
            "battery": [topic("Dc/Battery/Power")],
            "charge": [topic("Dc/Battery/Soc")],
            "grid": [topic(f"Ac/Grid/L{i}/Power") for i in range(1, self.phases + 1)],
            "load": [topic(f"Ac/Consumption/L{i}/Power") for i in range(1, self.phases + 1)],
        }


@dataclass(frozen=True, slots=True)
class Flow:
    solar_w: float | None = None
    load_w: float | None = None
    grid_w: float | None = None
    battery_w: float | None = None
    battery_percent: float | None = None
    simulated: bool = False

    @property
    def ports(self) -> tuple[float | None, ...]:
        """Positive means this port is supplying the common bus."""
        return (
            self.solar_w,
            -self.load_w if self.load_w else self.load_w,
            self.grid_w,
            -self.battery_w if self.battery_w else self.battery_w,
        )


def _reading(raw: JsonValue, key: str, *, ha: bool) -> float | None:
    if not isinstance(raw, dict):
        return None
    value = raw.get("state" if ha else "value")
    if isinstance(value, bool) or not isinstance(value, (float, int, str)):
        return None
    scale = 1.0
    if ha:
        attrs = raw.get("attributes")
        unit = attrs.get("unit_of_measurement") if isinstance(attrs, dict) else None
        if not isinstance(unit, str) or (unit != "%" if key == "charge" else unit not in WATTS):
            return None
        scale = WATTS.get(unit, 1.0)
    try:
        number = float(value) * scale
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(number) or (key in {"solar", "load", "charge"} and number < 0):
        return None
    return None if key == "charge" and number > MAX_PERCENT else number


class EnergyApp(MinutePage[EnergyConfig]):
    manifest = AppManifest(
        id="energy",
        name="Energy flow",
        category=AppCategory.UTILITIES,
        version="1.0.0",
        author="PixelHub",
        description="Read solar generation, battery charge, house load and grid flow "
        "from Home Assistant or Victron Venus OS.",
        icon_art=("..###..", ".#...#.", "#..#..#", "#######", "#..#..#", ".#...#.", "..###.."),
        profiles=PROFILES,
        min_width=64,
        min_height=32,
        frame_interval=5,
        refresh_interval=5,
        required_providers=(HOME_ASSISTANT, MQTT),
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
    )
    Config = EnergyConfig

    def __init__(self, config: EnergyConfig) -> None:
        super().__init__(config)
        self._feeds: dict[str, list[DataSubscription[JsonValue] | None]] = {}
        self._flow = Flow()
        self._updated: datetime | None = None

    async def start(self, ctx: AppContext) -> None:
        for key, refs in self.config.refs().items():
            feeds = self._feeds[key] = []
            for ref in refs:
                try:
                    feeds.append(ctx.subscribe_source(ref))
                except (LookupError, RuntimeError, ValueError):
                    feeds.append(None)

    async def stop(self) -> None:
        for feeds in self._feeds.values():
            for feed in feeds:
                if feed:
                    feed.close()
        self._feeds.clear()
        self._flow = Flow()
        self._updated = None

    def _sample(self, now: datetime) -> tuple[Flow, datetime | None]:
        if self.config.source == "simulated" or any(
            f and f.snapshot and f.snapshot.simulated
            for feeds in self._feeds.values()
            for f in feeds
        ):
            return Flow(3210, 1470, -420, 1320, 78, simulated=True), now
        ha = self.config.source == "homeassistant"
        stamps: list[datetime] = []

        def read(key: str, *, flip: bool = False) -> float | None:
            feeds = self._feeds.get(key)
            if not feeds:
                return None
            total = 0.0
            for feed in feeds:
                snap = feed.snapshot if feed else None
                if not snap or snap.is_stale(now):
                    return None
                number = _reading(snap.value, key, ha=ha)
                if number is None:
                    return None
                stamps.append(snap.fetched_at)
                total += number
            if not math.isfinite(total):
                return None
            return -total if ha and flip else total

        return Flow(
            read("solar"),
            read("load"),
            read("grid", flip=self.config.invert_grid),
            read("battery", flip=self.config.invert_battery),
            read("charge"),
        ), min(stamps, default=None)

    async def update(self, ctx: UpdateContext) -> None:
        self._flow, self._updated = self._sample(ctx.now)

    def state(self) -> dict[str, Any]:
        return {"source": self.config.source, **asdict(self._flow)}

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        draw(canvas, ctx, self._flow, self._updated, self.config.source)
