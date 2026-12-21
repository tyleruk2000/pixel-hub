"""Forza Motorsport Data Out via the local Sim Bridge."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from pixelhub.apps.iracing.model import lap_time
from pixelhub.apps.native import PROFILES, MinutePage, lettering
from pixelhub.integrations.simbridge.feed import SIM_BRIDGE, STALE_AFTER, SimBridgeFeed
from pixelhub.integrations.simbridge.protocol import ForzaTelemetry
from pixelhub.render import Align, load_font
from pixelhub.render.color import AMBER
from pixelhub.sdk import AppCategory, AppManifest, RenderProfile
from pixelhub.sdk.hires import Metrics, style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page
from pixelhub.sdk.panels import grid, value_tile
from pixelhub.sdk.screen import TEXT, draw_frame, fit_text

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.integrations.simbridge.state import SimState
    from pixelhub.sdk import AppContext, Canvas, DataSubscription, RenderContext, UpdateContext

_WIDE = 96
_FULL_HEIGHT = 56


class ForzaConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    units: Literal["km/h", "mph"] = Field(default="km/h", title="Speed unit")


class ForzaApp(MinutePage[ForzaConfig]):
    manifest = AppManifest(
        id="forza",
        name="Forza Motorsport",
        category=AppCategory.SPORT,
        description="Data Out speed, rpm and lap timing via the Sim Bridge or SimHub.",
        version="1.0.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        profiles=PROFILES,
        suits=("led_matrix", "browser", "eink", "lcd"),
        icon_art=("..###..", ".#...#.", "#....##", "#...#.#", "#..#..#", ".#...#.", "..###.."),
        required_providers=(SIM_BRIDGE,),
        refresh_interval=0.25,
        frame_interval=0.1,
    )
    Config = ForzaConfig

    def __init__(self, config: ForzaConfig) -> None:
        super().__init__(config)
        self._sub: DataSubscription[SimState] | None = None
        self._now: datetime | None = None

    async def start(self, ctx: AppContext) -> None:
        self._now = ctx.now
        self._sub = ctx.subscribe(SimBridgeFeed("forza"), render_on_change=False)

    async def stop(self) -> None:
        if self._sub:
            self._sub.close()
            self._sub = None

    async def update(self, ctx: UpdateContext) -> None:
        self._now = ctx.now

    def _reading(self, now: datetime | None) -> tuple[ForzaTelemetry | None, bool]:
        snap = self._sub.snapshot if self._sub else None
        if not snap or not now:
            return None, False
        packet = snap.value.telemetry
        if (
            not snap.value.sim_running
            or snap.is_stale(now)
            or not packet
            or now - packet.received_at >= STALE_AFTER
            or not isinstance(packet.value, ForzaTelemetry)
        ):
            return None, snap.simulated
        return packet.value, snap.simulated

    def state(self) -> dict[str, Any]:
        data, sim = self._reading(self._now)
        values = data.model_dump() if data else dict.fromkeys(ForzaTelemetry.model_fields)
        return {"running": bool(data), "simulated": sim, **values}

    def _speed(self, data: ForzaTelemetry) -> str:
        return str(
            round(data.speed_mps * (3.6 if self.config.units == "km/h" else 3600 / 1609.344))
        )

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        data, sim = self._reading(ctx.now)
        label = "SIM" if sim else "BRIDGE"
        if ctx.profile is RenderProfile.MATRIX:
            self._matrix(canvas, ctx, data, label)
            return
        style = style_for(ctx)
        body = draw_page(
            canvas,
            ctx,
            style,
            title="Forza",
            context=label,
            footer="Lap timing" if style.eink else "Data Out",
        )
        if not data:
            lettering(canvas, style, body, ["Waiting for race"], limit=body.height // 3)
        else:
            timing = [
                ("Last lap", lap_time(data.lap_last_s), ""),
                ("Best lap", lap_time(data.lap_best_s), ""),
            ]
            readings = (
                [("Lap", str(data.lap), ""), ("Position", str(data.position or "--"), "")]
                if style.eink
                else [
                    ("Speed", self._speed(data), self.config.units),
                    ("Gear", str(data.gear), ""),
                    ("Engine", str(round(data.rpm)), "rpm"),
                    ("Position", str(data.position or "--"), ""),
                ]
            ) + timing
            cols = len(readings) // 2 if body.width > body.height else 1
            cells = grid(
                body, cols, len(readings) // cols, gap=Metrics.of(canvas.width, canvas.height).gap
            )
            for cell, (title, value, unit) in zip(cells, readings, strict=True):
                value_tile(
                    canvas,
                    style,
                    cell,
                    title,
                    value,
                    unit=unit,
                    color=style.accent if title in {"Speed", "Best lap"} else style.text,
                )
        apply_burn_in_shift(canvas, ctx)

    def _matrix(
        self, canvas: Canvas, ctx: RenderContext, data: ForzaTelemetry | None, label: str
    ) -> None:
        wide = canvas.width >= _WIDE and canvas.height >= _FULL_HEIGHT
        footer = (
            f"L{data.lap}  P{data.position or '--'}  {round(data.rpm)} RPM"
            if data
            else "SIM BRIDGE"
        )
        body = draw_frame(canvas, ctx, title="FORZA", context=label, rule=AMBER, footer=footer)
        if data:
            primary = f"{self._speed(data)} {self.config.units.upper()}"
            secondary = f"G{data.gear}  {lap_time(data.lap_current_s) or '--'}"
        else:
            primary = "WAITING"
            secondary = "FOR RACE"
        for row, (text, name, color) in zip(
            body.rows(2),
            [
                (primary, "7x13B" if wide else "5x8", TEXT),
                (secondary, "6x10" if wide else "4x6", AMBER),
            ],
            strict=True,
        ):
            font = load_font(name)
            canvas.text(
                canvas.width // 2,
                row.y + (row.height - font.line_height) // 2,
                fit_text(text, font, body.width),
                font,
                color,
                align=Align.CENTER,
            )
