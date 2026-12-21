"""Single-service status and transition notifications, with no target details on screen."""

from __future__ import annotations

import hashlib
import math
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.providers.uptime import Check, GitHubActions, ServiceCheck
from pixelhub.sdk import (
    RGB,
    Align,
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    DataState,
    DataSubscription,
    Freshness,
    Rect,
    RenderContext,
    RenderProfile,
    UpdateContext,
    draw_data_notice,
    draw_frame,
    draw_notice,
    frame_layout,
    load_font,
)
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, draw_text, fit_size, style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    clock_text,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
    next_minute,
)
from pixelhub.sdk.screen import ALERT, CAUTION, GOOD, LABEL, fit_text, largest_font
from pixelhub.sdk.vector import Pen

_ICON_WIDTH = 120
_ICON_TEXT_LIMIT = 9
_NAMES = {"http": "HTTP", "tcp": "TCP", "kuma": "Uptime Kuma", "actions": "GitHub Actions"}
_TONE = {"Up": GOOD, "Passed": GOOD, "Down": ALERT, "Failed": ALERT, "Timed out": ALERT}


class UptimeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    view: Literal["http", "tcp", "kuma", "actions"] = "http"
    name: str = Field(
        default="Service",
        min_length=1,
        max_length=28,
        description="Public display name. Do not include a URL.",
    )
    credential: str = Field(
        default="uptime_endpoint",
        pattern=r"^uptime_[A-Za-z0-9_.-]+$",
        max_length=64,
        description="Credential name containing your exact HTTP, TCP or Kuma endpoint.",
    )
    allow_private: bool = Field(
        default=False, description="Allow your chosen service on a trusted local network."
    )
    monitor: str = Field(
        default="", max_length=96, description="Kuma monitor name. Match the name exactly."
    )
    repository: str = Field(
        default="",
        max_length=145,
        pattern=r"^(?:[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100})?$",
        description="GitHub owner/repository. Private access needs github_actions_token.",
    )
    branch: str = Field(
        default="", max_length=128, description="GitHub branch. Leave blank for all."
    )
    notify: bool = Field(
        default=False, description="Raise uptime.down and uptime.up when service status changes."
    )

    @field_validator("repository")
    @classmethod
    def valid_repository(cls, value: str) -> str:
        if value.rsplit("/", maxsplit=1)[-1] in {".", ".."}:
            raise ValueError("Give a repository name")
        return value


def _detail(check: Check, ctx: RenderContext) -> str:
    if check.run_number is not None:
        time = clock_text(check.updated_at, ctx) if check.updated_at else "--"
        return f"#{check.run_number}   {time}"
    text = f"{check.latency_ms:.0f} ms" if check.latency_ms is not None else "--"
    return f"HTTP {check.code}   {text}" if check.code else text


def _reading(check: Check, data: Freshness) -> tuple[str, RGB]:
    status = "UNKNOWN" if check.status == "--" else check.status.upper()
    if data.state == DataState.STALE or data.error:
        return ("LAST " + status if check.status in _TONE else status), CAUTION
    return status, _TONE.get(check.status, CAUTION)


def _signal(canvas: Canvas, style: Style, area: Rect, tone: RGB) -> None:
    """A single check result, with a separate waiting mark for uncertain readings."""
    x, y = area.x + area.width // 2, area.y + area.height // 2
    r = min(area.height, area.width) * 0.34
    ink = style.signal(tone)
    with Pen(canvas, style, area) as pen:
        # Registration marks frame the result. No gauge or inferred history.
        for direction in range(0, 360, 45):
            angle = math.radians(direction)
            a, b = math.cos(angle) * r, math.sin(angle) * r
            pen.line(
                [(x + a * 1.12, y + b * 1.12), (x + a * 1.24, y + b * 1.24)],
                style.muted,
                max(1.5, r * 0.025),
            )
        pen.circle(x, y, r, outline=ink, width=max(2, r * 0.07))
        pen.circle(x, y, r * 0.80, fill=style.panel, outline=style.border, width=max(1, r * 0.015))
        if tone == GOOD:
            pen.line(
                [(x - r * 0.46, y), (x - r * 0.12, y + r * 0.32), (x + r * 0.46, y - r * 0.32)],
                ink,
                r * 0.13,
            )
        elif tone == ALERT:
            for sign in (-1, 1):
                pen.line(
                    [(x - r * 0.36, y - sign * r * 0.36), (x + r * 0.36, y + sign * r * 0.36)],
                    ink,
                    r * 0.13,
                )
        else:
            for i in (-1, 0, 1):
                pen.dot(x + i * r * 0.35, y, r * 0.09, ink)


def _matrix_signal(canvas: Canvas, area: Rect, tone: RGB) -> None:
    x, y = area.x + area.width // 2, area.y + area.height // 2
    canvas.rect(x - 11, y - 11, 23, 23, tone)
    if tone == GOOD:
        for i in range(13):
            canvas.vline(x - 6 + i, y + 2 - abs(i - 4), 3, tone)
    elif tone == ALERT:
        for i in range(-5, 6):
            canvas.vline(x + i, y + i - 1, 3, tone)
            canvas.vline(x + i, y - i - 1, 3, tone)
    else:
        for i in (-5, 0, 5):
            canvas.rect(x + i - 1, y - 1, 3, 3, tone, filled=True)


class UptimeApp(AppPlugin[UptimeConfig]):
    manifest = AppManifest(
        id="uptime",
        name="Uptime",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.DIAGNOSTICS,
        description="Monitor one HTTP or TCP service, Uptime Kuma monitor or GitHub Actions run.",
        icon_art=(".......", "..#....", "..#..#.", "#.#.#.#", ".#.#...", "...#...", "......."),
        min_width=64,
        min_height=32,
        frame_interval=60.0,
        refresh_interval=10.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        required_providers=(ServiceCheck.id, GitHubActions.id),
    )
    Config = UptimeConfig

    def __init__(self, config: UptimeConfig) -> None:
        super().__init__(config)
        self._sub: DataSubscription[Check] | None = None
        self._ctx: AppContext | None = None
        self._last: str | None = None

    async def start(self, ctx: AppContext) -> None:
        self._ctx = ctx
        c = self.config
        if c.view == "actions":
            self._sub = ctx.subscribe(
                GitHubActions(c.repository, c.branch, ctx.secret("github_actions_token"))
            )
        else:
            self._sub = ctx.subscribe(
                ServiceCheck(
                    c.view,
                    ctx.secret(c.credential),
                    monitor=c.monitor,
                    allow_private=c.allow_private,
                )
            )

    async def stop(self) -> None:
        if self._sub:
            self._sub.close()
        self._sub = None
        self._ctx = None
        self._last = None

    async def update(self, ctx: UpdateContext) -> None:
        sub = self._sub
        if not self.config.notify or not self._ctx or not sub:
            return
        snap = sub.snapshot
        if not snap or snap.simulated or snap.is_stale(ctx.now) or sub.status().last_error:
            self._last = None
            return
        current = snap.value.status
        if current not in {"Up", "Down"}:
            self._last = None
            return
        if self._last is not None and current != self._last:
            kind = f"uptime.{current.lower()}"
            token = hashlib.sha256(str(sub.key).encode()).hexdigest()[:20]
            self._ctx.emit_event(
                kind, f"{self.config.name} {current.lower()}", dedupe_key=f"{kind}:{token}"
            )
        self._last = current

    def state(self) -> dict[str, Any]:
        snap = self._sub.snapshot if self._sub else None
        item = snap.value if snap else Check("--")
        return {
            "name": self.config.name,
            "view": self.config.view,
            "status": item.status,
            "latency_ms": item.latency_ms,
            "http_status": item.code,
            "run_number": item.run_number,
            "updated_at": item.updated_at.isoformat() if item.updated_at else None,
            "setup": item.setup,
            "simulated": bool(snap and snap.simulated),
            "stale": bool(self._sub and self._sub.status().stale),
            "checked_at": snap.fetched_at.isoformat() if snap else None,
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        snap = self._sub.snapshot if self._sub else None
        data = Freshness.of(self._sub, ctx.now)
        value = snap.value if snap else Check("--")
        title = _NAMES[self.config.view]
        setup = "Set repository" if self.config.view == "actions" else "Set endpoint"
        hint = "Open app settings" if self.config.view == "actions" else "Open Credentials"
        if self.config.view == "kuma" and not self.config.monitor:
            setup, hint = "Set monitor", "Open app settings"
        status, tone = _reading(value, data)
        if ctx.profile is RenderProfile.MATRIX:
            body = draw_frame(
                canvas,
                ctx,
                title=self.config.name.upper(),
                context=title.upper(),
                rule=tone,
                footer=f"CHECKED {clock_text(snap.fetched_at, ctx)}"
                if snap and not value.setup
                else "",
                data=data,
            )
            if value.setup:
                draw_notice(canvas, body, setup.upper(), [hint.upper()])
            elif snap is None:
                draw_data_notice(canvas, body, data)
            else:
                compact = frame_layout(canvas.width, canvas.height).compact
                sizes = (
                    ("7x13B", "6x10", "5x8", "4x6")
                    if compact
                    else ("10x20", "7x13B", "6x10", "4x6")
                )
                if not compact and body.width >= _ICON_WIDTH and len(status) <= _ICON_TEXT_LIMIT:
                    icon, body = body.columns([29, 0], gap=2)
                    _matrix_signal(canvas, icon, tone)
                font = largest_font(status, body.width, sizes)
                cx = body.x + body.width // 2
                y = body.y + (body.height - font.line_height - 8) // 2
                canvas.text(cx, y, status, font, tone, align=Align.CENTER)
                small = load_font("4x6")
                detail = _detail(value, ctx).upper().replace("HTTP ", "")
                canvas.text(
                    cx,
                    y + font.line_height + 2,
                    fit_text(detail, small, body.width),
                    small,
                    LABEL,
                    align=Align.CENTER,
                )
            return
        style = style_for(ctx)
        body = draw_page(
            canvas,
            ctx,
            style,
            title=self.config.name,
            context=title,
            footer="Last check",
            data=data,
            updated=snap.fetched_at if snap else None,
            status=tone,
        )
        if value.setup:
            draw_page_notice(canvas, style, body, setup, [hint])
        elif snap is None:
            draw_page_data_notice(canvas, style, body, data)
        else:
            metrics = Metrics.of(canvas.width, canvas.height)
            if metrics.tall:
                icon, body = body.rows(2)
            else:
                icon, body = body.columns([body.width * 2 // 5, 0], gap=metrics.gap)
            _signal(canvas, style, icon, tone)
            cx = body.x + body.width // 2
            middle = body.y + body.height // 2
            size = fit_size(
                status,
                body.width,
                max_size=min(body.height // 2, metrics.em * 6),
                weight="semibold",
            )
            y = middle + cap(size) // 2 - metrics.em
            draw_text(
                canvas,
                style,
                cx,
                y,
                status,
                size=size,
                weight="semibold",
                align=Align.CENTER,
                color=style.signal(tone),
            )
            draw_fitted(
                canvas,
                style,
                cx,
                y + metrics.em * 2,
                _detail(value, ctx),
                size=round(metrics.em * 1.4),
                width=body.width,
                align=Align.CENTER,
                color=style.muted,
            )
        apply_burn_in_shift(canvas, ctx)

    def next_change(self, ctx: RenderContext) -> datetime:
        return next_minute(ctx.now.astimezone(UTC))
