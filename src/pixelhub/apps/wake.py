"""A deliberately manual local broadcast. No polling or inferred power state."""

from __future__ import annotations

import asyncio
import re
import socket
import time
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.apps.native import PROFILES, MinutePage, lettering
from pixelhub.render import Align, load_font
from pixelhub.render.color import AMBER
from pixelhub.sdk import (
    ActionError,
    AppAction,
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    RenderContext,
    RenderProfile,
)
from pixelhub.sdk.hires import style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page
from pixelhub.sdk.screen import TEXT, draw_frame, fit_text

_WIDE = 96


class WakeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(default="Computer", min_length=1, max_length=24, title="Device name")
    source: Literal["simulated", "local"] = Field(
        default="simulated",
        description="Choose local to send a packet. Simulated keeps requests on this hub.",
    )
    mac: str = Field(
        default="",
        max_length=17,
        title="Ethernet MAC address",
        description="Six pairs of hexadecimal digits. Enable Wake-on-LAN on the computer first.",
    )

    @field_validator("mac")
    @classmethod
    def _address(cls, value: str) -> str:
        if not value:
            return ""
        compact = value.upper().replace("-", ":")
        if not re.fullmatch(r"(?:[A-F0-9]{2}:){5}[A-F0-9]{2}|[A-F0-9]{12}", compact):
            raise ValueError("Enter six hexadecimal pairs separated by colons or hyphens.")
        address = bytes.fromhex(compact.replace(":", ""))
        if not any(address) or address[0] & 1:
            raise ValueError("Enter an individual adapter address.")
        return address.hex(":").upper()


def _broadcast(mac: str) -> None:
    payload = b"\xff" * 6 + bytes.fromhex(mac.replace(":", "")) * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.settimeout(1)
        udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        udp.sendto(payload, ("255.255.255.255", 9))


class WakeApp(MinutePage[WakeConfig]):
    manifest = AppManifest(
        id="wake",
        name="Wake-on-LAN",
        category=AppCategory.UTILITIES,
        description="Send one local wake request. Power status remains unknown.",
        version="1.0.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        profiles=PROFILES,
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        icon_art=("...#...", ".#.#.#.", "#..#..#", "#..#..#", "#.....#", ".#...#.", "..###.."),
        actions=(AppAction(id="wake", label="Send wake request", when="can_wake"),),
        frame_interval=60.0,
        refresh_interval=60.0,
    )
    Config = WakeConfig

    def __init__(self, config: WakeConfig) -> None:
        super().__init__(config)
        self._demo = config.source == "simulated"
        self._ready = self._demo or bool(config.mac)
        self._sent: datetime | None = None
        self._next = 0.0

    def state(self) -> dict[str, Any]:
        return {
            "name": self.config.name,
            "simulated": self._demo,
            "can_wake": self._ready,
            "online": None,
            "last_request": self._sent.isoformat() if self._sent else None,
        }

    async def on_action(self, action_id: str, ctx: AppContext) -> None:
        if action_id != "wake" or ctx.source != "api":
            raise ActionError("Use the wake control in PixelHub management.")
        if not self._ready:
            raise ActionError("Set the computer's MAC address first.")
        now = time.monotonic()
        if now < self._next:
            raise ActionError("Wait 10 seconds before requesting another wake.")
        self._next = now + 10
        if not self._demo:
            try:
                await asyncio.to_thread(_broadcast, self.config.mac)
            except OSError as exc:
                raise ActionError("The local network could not send the wake request.") from exc
        self._sent = ctx.now.astimezone(UTC)
        ctx.request_render()

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        mode = "SIM" if self._demo else "LAN"
        name = self.config.name
        status = "READY" if self._ready else "SET MAC"
        if self._sent:
            status = "SENT " + self._sent.strftime("%H:%M") + " UTC"
        if ctx.profile is RenderProfile.MATRIX:
            body = draw_frame(
                canvas, ctx, title="WAKE", context=mode, rule=AMBER, footer="POWER  --"
            )
            for row, (text, font_name, color) in zip(
                body.rows(2),
                [
                    (name, "6x10" if canvas.width >= _WIDE else "5x8", TEXT),
                    (status, "4x6" if canvas.width < _WIDE else "5x8", AMBER),
                ],
                strict=True,
            ):
                font = load_font(font_name)
                canvas.text(
                    canvas.width // 2,
                    row.y + (row.height - font.line_height) // 2,
                    fit_text(text, font, body.width),
                    font,
                    color,
                    align=Align.CENTER,
                )
            return
        style = style_for(ctx)
        body = draw_page(canvas, ctx, style, title="Wake-on-LAN", context=mode, footer="POWER  --")
        top, bottom = body.rows(2)
        lettering(canvas, style, top, [name], limit=top.height)
        canvas.hline(body.x, bottom.y, body.width, style.border)
        lettering(canvas, style, bottom, [status], limit=bottom.height // 2, color=style.accent)
        apply_burn_in_shift(canvas, ctx)
