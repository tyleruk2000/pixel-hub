"""Aggregate host metrics and read-only views of owner-designated custom sources."""

from __future__ import annotations

from dataclasses import asdict, replace
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from pixelhub.apps.infrastructure.readings import Reading, readings
from pixelhub.apps.native import PROFILES, RotatingPage
from pixelhub.providers.host_metrics import HostMetrics, sample
from pixelhub.sdk import (
    Align,
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    DataSubscription,
    Freshness,
    Rect,
    RenderContext,
    RenderProfile,
    draw_data_notice,
    draw_frame,
    draw_notice,
    frame_layout,
    load_font,
)
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, fit_size, style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
    next_minute,
)
from pixelhub.sdk.screen import (
    ALERT,
    CAUTION,
    FAINT,
    GOOD,
    LABEL,
    TEXT,
    WIDE_MARGIN_MIN_WIDTH,
    fit_text,
)
from pixelhub.sdk.sources import CUSTOM_FILE, CUSTOM_HTTP, WEBHOOK, CustomSourceRef

_TITLES = {
    "system": "System",
    "docker": "Docker",
    "proxmox": "Proxmox",
    "kubernetes": "Kubernetes",
    "prometheus": "Prometheus",
    "grafana": "Grafana",
}
_TONES = {
    "OK": GOOD,
    "Running": GOOD,
    "Dead": ALERT,
    "Paused": CAUTION,
    "Restarting": CAUTION,
    "FAILING": ALERT,
}


class InfrastructureConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    view: Literal["system", "prometheus", "grafana", "kubernetes", "proxmox", "docker"] = "system"
    source: str = Field(
        default="",
        pattern=r"^(?:[a-z0-9][a-z0-9_-]{0,31})?$",
        description="Custom HTTP JSON, webhook or local file ID. Not needed for System.",
    )
    label: str = Field(
        default="", max_length=28, description="Optional display name for this source."
    )
    unit: str = Field(default="", max_length=8, description="Optional Prometheus display unit.")


def _fraction(item: Reading, rows: list[Reading]) -> float | None:
    if len(rows) == 1 or not isinstance(item.value, (int, float)):
        return None
    if item.unit == "%":
        return min(1, max(0, item.value / 100))
    total = rows[0].value
    if rows[0].label == "Desired" and isinstance(total, (int, float)) and total > 0:
        return min(1, max(0, item.value / total))
    return None


def _matrix(canvas: Canvas, body: Rect, rows: list[Reading]) -> None:
    compact = (
        frame_layout(canvas.width, canvas.height).compact or canvas.width < WIDE_MARGIN_MIN_WIDTH
    )
    font = load_font("4x6" if compact else "5x8")
    for row, item in zip(body.rows(len(rows)), rows, strict=True):
        value = item.text().upper()
        y = row.y + (row.height - font.line_height) // 2
        width = row.width - font.text_width(value) - 2
        percent = _fraction(item, rows)
        if not compact and percent is not None:
            x = row.x + font.text_width("AVAILABLE") + 4
            span = row.right - x - font.text_width("100.0%") - 3
            canvas.rect(x, y + 2, span, 4, FAINT, filled=True)
            canvas.rect(x, y + 2, round(span * percent), 4, CAUTION, filled=True)
        canvas.text(row.x, y, fit_text(item.label.upper(), font, width), font, LABEL)
        canvas.text(row.right, y, value, font, _TONES.get(item.text(), TEXT), align=Align.RIGHT)


def _page(canvas: Canvas, body: Rect, style: Style, rows: list[Reading]) -> None:
    metrics = Metrics.of(canvas.width, canvas.height)
    tall = body.height > body.width
    for row, item in zip(body.rows(len(rows)), rows, strict=True):
        value = item.text()
        size = fit_size(
            value,
            row.width if tall else row.width // 2,
            max_size=min(metrics.em * 4, round(row.height * 0.45)),
            weight="semibold",
        )
        label = max(metrics.label_for(style), round(size * 0.62))
        y = row.y + row.height // 2
        if tall:
            label_y = y - metrics.gap
            baseline = y + cap(size) + metrics.gap
            left = row.width
        else:
            label_y = y + cap(label) // 2
            baseline = y + cap(size) // 2
            left = row.width // 2 - metrics.gap
        draw_fitted(
            canvas,
            style,
            row.x,
            label_y,
            item.label,
            size=label,
            width=left,
            color=style.muted,
            weight="semibold",
        )
        color = _TONES.get(value)
        draw_fitted(
            canvas,
            style,
            row.right,
            baseline,
            value,
            width=row.width if tall else row.width // 2,
            size=size,
            weight="semibold",
            color=style.signal(color) if color else style.text,
            align=Align.RIGHT,
        )
        fraction = _fraction(item, rows)
        if fraction is not None and not tall:
            start = row.x + row.width // 4
            width = row.width // 2
            height = max(3, round(row.height * 0.25))
            track = y - height // 2
            canvas.rect(start, track, width, height, style.border, filled=not style.eink)
            canvas.rect(start, track, round(fraction * width), height, style.accent, filled=True)
        if row.bottom < body.bottom:
            canvas.hline(row.x, row.bottom, row.width, style.border)


class InfrastructureApp(RotatingPage[InfrastructureConfig]):
    manifest = AppManifest(
        id="infrastructure",
        name="Infrastructure",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.DIAGNOSTICS,
        description="Host resources and read-only summaries from your monitoring services.",
        icon_art=("#######", "#....##", "#######", ".......", "#######", "#....##", "#######"),
        min_width=64,
        min_height=32,
        frame_interval=10.0,
        profiles=PROFILES,
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        required_providers=(HostMetrics.id, CUSTOM_HTTP, CUSTOM_FILE, WEBHOOK),
    )
    Config = InfrastructureConfig

    def __init__(self, config: InfrastructureConfig) -> None:
        super().__init__(config)
        self._sub: DataSubscription[JsonValue] | None = None
        self._configured = False

    async def start(self, ctx: AppContext) -> None:
        view = self.config.view
        self._configured = view == "system"
        if view != "system" and self.config.source:
            try:
                self._sub = ctx.subscribe_source(CustomSourceRef(source=self.config.source))
            except (LookupError, ValueError, RuntimeError):
                self._sub = None
            else:
                self._configured = True
                return
        self._sub = ctx.subscribe(HostMetrics(view))

    async def stop(self) -> None:
        if self._sub:
            self._sub.close()
            self._sub = None
        self._configured = False

    def _rows(self) -> list[Reading]:
        snap = self._sub.snapshot if self._sub else None
        if not snap:
            return []
        view = self.config.view
        value = sample(view, snap.fetched_at) if snap.simulated else snap.value
        items = readings(view, value)
        if view == "prometheus":
            items[0] = replace(items[0], unit=self.config.unit)
        return items

    def state(self) -> dict[str, Any]:
        snap = self._sub.snapshot if self._sub else None
        return {
            "view": self.config.view,
            "label": self.config.label,
            "configured": self._configured,
            "simulated": bool(snap and snap.simulated),
            "stale": bool(self._sub and self._sub.status().stale),
            "fetched_at": snap.fetched_at.isoformat() if snap else None,
            "readings": [asdict(item) for item in self._rows()],
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        snap = self._sub.snapshot if self._sub else None
        data = Freshness.of(self._sub, ctx.now)
        # Never relay raw custom-source errors, addresses or response text to a shared screen.
        if data.error:
            data = replace(data, error="Check source")
        missing = not self._configured and not data.simulated
        items = self._rows()
        count = max(1, (len(items) + 3) // 4)
        page = self.page(ctx, 10, count)
        rows = items[page * 4 : (page + 1) * 4]
        title = _TITLES[self.config.view]
        context = self.config.label
        footer = (
            f"{page + 1}/{count}"
            if count > 1
            else "Local host"
            if self.config.view == "system"
            else ""
        )
        if ctx.profile is RenderProfile.MATRIX:
            body = draw_frame(
                canvas, ctx, title=title.upper(), context=context.upper(), footer=footer, data=data
            )
            if missing:
                draw_notice(canvas, body, "SET SOURCE", ["IN SETTINGS"])
            elif snap is None:
                draw_data_notice(canvas, body, data)
            elif not rows:
                draw_notice(canvas, body, "NO CONTAINERS")
            else:
                _matrix(canvas, body, rows)
            return
        style = style_for(ctx)
        body = draw_page(
            canvas,
            ctx,
            style,
            title=title,
            context=context,
            footer=footer,
            data=data,
            updated=snap.fetched_at if snap else None,
        )
        if missing:
            draw_page_notice(canvas, style, body, "Set source", ["Add a custom source in Settings"])
        elif snap is None:
            draw_page_data_notice(canvas, style, body, data)
        elif not rows:
            draw_page_notice(canvas, style, body, "No containers")
        else:
            _page(canvas, body, style, rows)
        apply_burn_in_shift(canvas, ctx)

    def next_change(self, ctx: RenderContext) -> datetime | None:
        if ctx.profile is RenderProfile.EINK:
            return next_minute(ctx.now.astimezone(UTC))
        return None
