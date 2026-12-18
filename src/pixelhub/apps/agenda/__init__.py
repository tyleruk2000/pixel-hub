"""An upcoming calendar with a single privacy boundary for pixels, state and events."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from pixelhub.providers.icalendar import CalendarFeed, CalendarSource, Occurrence, upcoming
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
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
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, draw_text, style_for, width_of
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    clock_text,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
    next_minute,
)
from pixelhub.sdk.screen import CAUTION, LABEL, TEXT, WIDE_MARGIN_MIN_WIDTH, fit_text

_WEEKDAY = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class AgendaConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    credential: str = Field(
        default="agenda_url",
        pattern=r"^agenda_[A-Za-z0-9_.-]+$",
        max_length=64,
        description="Name of an agenda_ credential in Settings. Never paste a link here.",
    )
    privacy: bool = Field(
        default=True,
        description="Replace all event titles with Busy on screens, dashboards and notifications.",
    )
    notify_minutes: int = Field(
        default=0,
        ge=0,
        le=120,
        description="Minutes before each timed event to notify. Zero disables reminders.",
    )


def _when(item: Occurrence, ctx: RenderContext) -> tuple[str, str]:
    start = ctx.preferences.localize(item.start)
    today = ctx.preferences.localize(ctx.now).date()
    if item.start <= ctx.now < item.end:
        day = "Now"
    elif start.date() == today:
        day = "Today"
    else:
        day = _WEEKDAY[start.weekday()]
    return day, "All day" if item.all_day else clock_text(item.start, ctx)


def _matrix(canvas: Canvas, ctx: RenderContext, body: Rect, items: list[Occurrence]) -> None:
    compact = (
        frame_layout(canvas.width, canvas.height).compact or canvas.width < WIDE_MARGIN_MIN_WIDTH
    )
    font = load_font("4x6" if compact else "5x8")
    count = min(4, body.height // 12) if compact else 4
    for row, item in zip(body.rows(count), items, strict=False):
        day, stamp = _when(item, ctx)
        local = ctx.preferences.localize(item.start)
        if compact:
            # Use the header and first line for when, leaving a full line for the name.
            label = f"{day} {stamp}".upper()
            canvas.text(row.x, row.y, fit_text(label, font, row.width), font, CAUTION)
            canvas.text(row.x, row.y + 6, fit_text(item.title.upper(), font, row.width), font, TEXT)
        else:
            y = row.y + (row.height - font.line_height) // 2
            day = _WEEKDAY[local.weekday()] if day == "Today" else day
            canvas.text(row.x, y, day.upper(), font, LABEL)
            time = "ALL" if item.all_day else local.strftime("%H:%M")
            canvas.text(row.x + 20, y, time, font, CAUTION)
            canvas.text(
                row.x + 50, y, fit_text(item.title.upper(), font, row.width - 50), font, TEXT
            )


def _page(
    canvas: Canvas, ctx: RenderContext, style: Style, body: Rect, items: list[Occurrence]
) -> None:
    metrics = Metrics.of(canvas.width, canvas.height)
    tall = body.height > body.width
    minimum = metrics.label_for(style)
    count = max(1, min(5, body.height // (minimum * (4 if tall else 2))))
    rows = body.rows(count)
    size = min(round(metrics.em * 1.45), rows[0].height // (3 if tall else 2))
    label = max(minimum, round(size * 0.8))
    day_width = width_of("Today", label, "semibold") + metrics.gap * 2
    long_stamp = width_of("12:59 pm to 12:59 pm", label, "semibold")
    show_end = day_width + long_stamp + metrics.gap < body.width * (1.0 if tall else 0.67)
    stamp_width = (
        long_stamp if show_end else width_of("12:59 pm", label, "semibold")
    ) + metrics.gap * 2
    for row, item in zip(rows, items, strict=False):
        day, stamp = _when(item, ctx)
        if (
            show_end
            and not item.all_day
            and item.end > item.start
            and (
                ctx.preferences.localize(item.start).date()
                == ctx.preferences.localize(item.end).date()
            )
        ):
            stamp += f" to {clock_text(item.end, ctx)}"
        mid = row.y + row.height // 2
        y = mid - metrics.gap // 2 if tall else mid + cap(label) // 2
        draw_text(canvas, style, row.x, y, day, size=label, color=style.muted)
        draw_text(
            canvas,
            style,
            row.x + day_width,
            y,
            stamp,
            size=label,
            weight="semibold",
            color=style.accent,
        )
        x = row.x if tall else row.x + day_width + stamp_width
        baseline = mid + cap(size) + metrics.gap if tall else mid + cap(size) // 2
        draw_fitted(
            canvas,
            style,
            x,
            baseline,
            item.title,
            width=row.right - x,
            size=size,
            weight="semibold",
        )
        if row.bottom < body.bottom:
            canvas.hline(row.x, row.bottom, row.width, style.border)


class AgendaApp(AppPlugin[AgendaConfig]):
    manifest = AppManifest(
        id="agenda",
        name="Agenda",
        category=AppCategory.UTILITIES,
        description="Your next seven days from a private iCalendar link. Titles hidden by default.",
        version="1.0.0",
        author="PixelHub",
        icon_art=(".#...#.", "#######", "#.....#", "#######", "#.##..#", "#.....#", "#######"),
        min_width=64,
        min_height=32,
        frame_interval=60.0,
        refresh_interval=60.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        required_providers=(CalendarSource.id,),
    )
    Config = AgendaConfig

    def __init__(self, config: AgendaConfig) -> None:
        super().__init__(config)
        self._ctx: AppContext | None = None
        self._sub: DataSubscription[CalendarFeed] | None = None
        self._now: datetime | None = None
        self._configured = False
        self._notified: set[str] = set()
        self._last_feed: CalendarFeed | None = None
        self._minute: datetime | None = None
        self._items: list[Occurrence] = []

    async def start(self, ctx: AppContext) -> None:
        self._ctx = ctx
        self._now = ctx.now
        url = ctx.secret(self.config.credential)
        self._configured = bool(url)
        self._sub = ctx.subscribe(CalendarSource(url, ctx.preferences.timezone))

    async def stop(self) -> None:
        if self._sub:
            self._sub.close()
        self._sub = None
        self._ctx = None
        self._last_feed = None
        self._items = []
        self._configured = False

    def _visible(self, now: datetime) -> list[Occurrence]:
        snap = self._sub.snapshot if self._sub else None
        if snap is None:
            return []
        minute = now.astimezone(UTC).replace(second=0, microsecond=0)
        if snap.value is not self._last_feed or minute != self._minute:
            items = upcoming(snap.value, minute)
            if self.config.privacy:
                items = [replace(item, title="Busy") for item in items]
            self._items = items
            self._minute = minute
            self._last_feed = snap.value
        return self._items

    async def update(self, ctx: UpdateContext) -> None:
        self._now = ctx.now
        snap = self._sub.snapshot if self._sub else None
        if (
            not self.config.notify_minutes
            or not self._ctx
            or not snap
            or snap.simulated
            or snap.is_stale(ctx.now)
        ):
            return
        now = ctx.now.astimezone(UTC)
        threshold = now + timedelta(minutes=self.config.notify_minutes)
        active = set()
        for item in self._visible(now):
            if item.all_day or not now < item.start <= threshold:
                continue
            active.add(item.key)
            if item.key not in self._notified:
                start = ctx.preferences.localize(item.start)
                self._ctx.emit_event(
                    "agenda.starting_soon",
                    item.title[:48],
                    detail=f"Starts at {start:%H:%M}",
                    dedupe_key=f"agenda:{item.key}",
                )
        self._notified = active

    def state(self) -> dict[str, Any]:
        snap = self._sub.snapshot if self._sub else None
        items = self._visible(self._now) if self._now else []
        return {
            "configured": self._configured,
            "privacy": self.config.privacy,
            "simulated": bool(snap and snap.simulated),
            "stale": bool(self._sub and self._sub.status().stale),
            "fetched_at": snap.fetched_at.isoformat() if snap else None,
            "skipped": snap.value.skipped if snap else 0,
            "events": [
                {
                    "title": i.title,
                    "start": i.start.isoformat(),
                    "end": i.end.isoformat(),
                    "all_day": i.all_day,
                }
                for i in items
            ],
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        snap = self._sub.snapshot if self._sub else None
        data = Freshness.of(self._sub, ctx.now)
        missing = not self._configured and not data.simulated
        skipped = snap.value.skipped if snap else 0
        items = self._visible(ctx.now)
        today = ctx.preferences.localize(ctx.now)
        label = "Partial" if skipped else "Private" if self.config.privacy else f"{today:%d/%m}"
        if ctx.profile is RenderProfile.MATRIX:
            body = draw_frame(
                canvas, ctx, title="AGENDA", context=label.upper(), footer="NEXT 7 DAYS", data=data
            )
            if missing:
                draw_notice(canvas, body, "SET CALENDAR", ["IN CREDENTIALS"])
            elif snap is None:
                draw_data_notice(canvas, body, data)
            elif not items:
                draw_notice(
                    canvas, body, "PARTIAL FEED" if skipped else "NO EVENTS", ["NEXT 7 DAYS"]
                )
            else:
                _matrix(canvas, ctx, body, items)
            return
        style = style_for(ctx)
        body = draw_page(
            canvas,
            ctx,
            style,
            title="Agenda",
            context=label,
            footer="Next 7 days",
            data=data,
            updated=snap.fetched_at if snap else None,
        )
        if missing:
            draw_page_notice(canvas, style, body, "Set calendar", ["Add a link in Credentials"])
        elif snap is None:
            draw_page_data_notice(canvas, style, body, data)
        elif not items:
            draw_page_notice(
                canvas, style, body, "Partial calendar" if skipped else "No events", ["Next 7 days"]
            )
        else:
            _page(canvas, ctx, style, body, items)
        apply_burn_in_shift(canvas, ctx)

    def next_change(self, ctx: RenderContext) -> datetime:
        return next_minute(ctx.now.astimezone(UTC))
