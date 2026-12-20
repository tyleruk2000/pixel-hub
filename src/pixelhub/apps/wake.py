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
    RGB,
    ActionError,
    AppAction,
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    Rect,
    RenderContext,
    RenderProfile,
)
from pixelhub.sdk.hires import Metrics, Style, draw_fitted, style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page
from pixelhub.sdk.screen import ALERT, LABEL, SIM, TEXT, draw_frame, fit_text
from pixelhub.sdk.vector import Pen

_WIDE = 96
_PLUG_HEIGHT = 23
_STATUS_WIDTH = 70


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
        self._failed = False

    def state(self) -> dict[str, Any]:
        return {
            "name": self.config.name,
            "simulated": self._demo,
            "can_wake": self._ready,
            "online": None,
            "send_failed": self._failed,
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
                self._failed = True
                ctx.request_render()
                raise ActionError("The local network could not send the wake request.") from exc
        self._failed = False
        self._sent = ctx.now.astimezone(UTC)
        ctx.request_render()

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        mode = "SIM" if self._demo else "LAN"
        name = self.config.name
        status = "READY TO SEND" if self._ready else "SET MAC"
        if self._failed:
            status = "SEND FAILED"
        elif self._sent:
            status = "SENT " + self._sent.strftime("%H:%M") + " UTC"
        if ctx.profile is RenderProfile.MATRIX:
            signal = ALERT if self._failed else SIM if self._demo else AMBER
            body = draw_frame(
                canvas, ctx, title="WAKE", context=mode, rule=signal, footer="POWER  --"
            )
            if canvas.width >= _WIDE and body.height >= _PLUG_HEIGHT:
                jack, body = body.columns([28, 0], gap=4)
                x, y = jack.x + 5, jack.y + (jack.height - _PLUG_HEIGHT) // 2
                canvas.rect(x, y, 18, 15, LABEL)
                for i in range(8):
                    canvas.vline(x + 2 * i + 2, y + 1, 6, signal)
                canvas.rect(x + 3, y + 9, 12, 9, TEXT, filled=True)
                canvas.rect(x + 6, y + 11, 6, 5, signal, filled=True)
                canvas.rect(x + 7, y + 18, 4, 5, LABEL, filled=True)
            for row, (text, font_name, color) in zip(
                body.rows(2),
                [
                    (name, "6x10" if canvas.width >= _WIDE else "5x8", TEXT),
                    (status, "4x6" if body.width < _STATUS_WIDTH else "5x8", signal),
                ],
                strict=True,
            ):
                font = load_font(font_name)
                canvas.text(
                    body.x + body.width // 2,
                    row.y + (row.height - font.line_height) // 2,
                    fit_text(text, font, body.width),
                    font,
                    color,
                    align=Align.CENTER,
                )
            return
        style = style_for(ctx)
        signal = style.alert if self._failed else style.sim if self._demo else style.accent
        body = draw_page(
            canvas, ctx, style, title="Wake-on-LAN", context=mode, footer="POWER  --", status=signal
        )
        m = Metrics.of(canvas.width, canvas.height)
        if m.tall:
            jack, body = body.rows(2)
        else:
            jack, body = body.columns([body.width * 2 // 5, 0], gap=m.gap)
        self._jack(canvas, style, jack, signal)
        top, bottom = body.rows(2)
        lettering(canvas, style, top, [name], limit=m.em * (3 if m.tall else 4))
        canvas.hline(body.x, bottom.y, body.width, style.border)
        draw_fitted(
            canvas,
            style,
            body.x + body.width // 2,
            bottom.y + bottom.height // 2,
            status,
            size=m.em * 2,
            width=body.width,
            weight="semibold",
            align=Align.CENTER,
            color=signal,
        )
        apply_burn_in_shift(canvas, ctx)

    def _jack(self, canvas: Canvas, style: Style, area: Rect, wire: RGB) -> None:
        """A wired plug stands for a packet request. There is no receiver power light."""
        x, y = area.x + area.width // 2, area.y + area.height // 2
        u = min(area.width, area.height) / 32

        def box(left: int, top: int, w: int, h: int) -> Rect:
            return Rect(round(x + left * u), round(y + top * u), round(w * u), round(h * u))

        with Pen(canvas, style, area) as pen:
            # Cable, stepped strain relief and clear shell.
            pen.line([(x, y + 6 * u), (x, y + 13 * u)], style.muted, 3 * u)
            pen.rect(box(-6, 1, 12, 8), fill=style.faint, radius=u)
            for offset in (4, 6):
                pen.line(
                    [(x - 4 * u, y + offset * u), (x + 4 * u, y + offset * u)],
                    style.background,
                    max(1.5, u / 2),
                )
            pen.rect(
                box(-9, -10, 18, 13),
                fill=style.panel,
                outline=style.text,
                width=max(2, u / 2),
                radius=u,
            )
            for i in range(8):
                a = x + (2 * i - 7) * u
                pen.line([(a, y - 8 * u), (a, y - 4 * u)], wire, u)
            pen.rect(box(-4, -2, 8, 5), fill=wire, radius=u / 2)
            pen.line([(x - 2 * u, y), (x + 2 * u, y)], style.background, max(1.5, u / 2))
            if self._sent and not self._failed:
                for i in (-1, 0, 1):
                    pen.line([(x + 5 * i * u, y - 12 * u), (x + 6 * i * u, y - 15 * u)], wire, u)
            if self._failed or not self._ready:
                pen.circle(
                    x + 8 * u, y + 4 * u, 4 * u, fill=wire, outline=style.background, width=2
                )
                pen.line([(x + 8 * u, y + 2 * u), (x + 8 * u, y + 4 * u)], style.background, u)
                pen.dot(x + 8 * u, y + 6 * u, u * 0.55, style.background)
