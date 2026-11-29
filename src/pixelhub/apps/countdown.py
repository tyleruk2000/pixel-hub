"""Countdown: named moments (``HOLIDAY``, ``RACE DAY``) as a large ``DD HH MM SS`` block.

Each target is a wall-clock date and time in the configured zone (else the system
zone). Before it the screen counts down; on its local day it shows ``TODAY``; after
that it counts up (or drops out). Several targets rotate. When a target passes while
the app runs, it raises ``countdown.reached`` once (deduplicated by target id, also
across settings saves). Remaining time is real elapsed time, so a countdown across a
DST change is an hour shorter or longer than the calendar suggests.
"""

from __future__ import annotations

import zoneinfo
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    WithJsonSchema,
    field_validator,
)

from pixelhub.apps import countdown_hires as hires
from pixelhub.apps.hero import Group, draw_hero, draw_word
from pixelhub.render.color import ICE, scale
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    ColorValue,
    Preferences,
    RenderContext,
    RenderProfile,
    TimeZoneName,
    UpdateContext,
    draw_frame,
    draw_notice,
    frame_layout,
)
from pixelhub.sdk.hires import style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page, draw_page_notice, next_minute
from pixelhub.sdk.screen import ACCENT, GOOD, LABEL, STALE
from pixelhub.sdk.widgets import page_index

MAX_TARGETS = 4
REACHED_GRACE = timedelta(minutes=15)
"""A target that passed longer ago than this when first seen raises no event."""
WIDE = 96
"""From this width the seconds group is always shown."""
DIM = 0.45


def _parse_local(value: object) -> object:
    """``2026-12-25``, ``2026-12-25 18:30`` or ISO ``2026-12-25T18:30:00``: a naive time."""
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, date):
        moment = datetime.combine(value, datetime.min.time())
    elif isinstance(value, str):
        try:
            moment = datetime.fromisoformat(value.strip())
        except ValueError as exc:
            raise ValueError("expected a date and time such as 2026-12-25 18:30") from exc
    else:
        return value
    if moment.tzinfo is not None:
        raise ValueError("give a local time without an offset; set the zone in 'timezone'")
    return moment.replace(second=moment.second, microsecond=0)


LocalDateTime = Annotated[
    datetime,
    BeforeValidator(_parse_local),
    PlainSerializer(lambda m: m.isoformat(sep=" ", timespec="minutes"), return_type=str),
    WithJsonSchema(
        {
            "type": "string",
            "description": "Local date and time, e.g. 2026-12-25 18:30 (or just 2026-12-25)",
            "examples": ["2026-12-25 00:00"],
        }
    ),
]


class CountdownConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_1: str = Field(default="HOLIDAY", max_length=16, description="Name shown in the header")
    at_1: LocalDateTime | None = Field(
        default=None, description="When, e.g. 2026-12-25 00:00. Empty: not used"
    )
    event_2: str = Field(default="", max_length=16, description="Name shown in the header")
    at_2: LocalDateTime | None = Field(default=None, description="Empty: not used")
    event_3: str = Field(default="", max_length=16, description="Name shown in the header")
    at_3: LocalDateTime | None = Field(default=None, description="Empty: not used")
    event_4: str = Field(default="", max_length=16, description="Name shown in the header")
    at_4: LocalDateTime | None = Field(default=None, description="Empty: not used")
    timezone: TimeZoneName | None = Field(
        default=None, description="Zone the times are in. Empty follows the system setting."
    )
    display: Literal["full", "days"] = Field(
        default="full", description="'full': days, hours, minutes, seconds; 'days': days only"
    )
    after: Literal["elapsed", "hide"] = Field(
        default="elapsed",
        description="After a target's day: count up the time since it, or stop showing it",
    )
    rotate_seconds: int = Field(default=10, ge=3, le=600, description="Seconds per target")
    color: ColorValue = ICE

    @field_validator("at_1", "at_2", "at_3", "at_4", "timezone", mode="before")
    @classmethod
    def _empty_is_unset(cls, value: object) -> object:
        return None if value == "" else value


@dataclass(frozen=True, slots=True)
class Target:
    id: str
    """Stable while the label and time are unchanged: dedupes the reached event."""
    label: str
    at: datetime
    """Aware, in the configured zone."""


def targets(config: CountdownConfig, zone: tzinfo) -> list[Target]:
    found: list[Target] = []
    for n in range(1, MAX_TARGETS + 1):
        moment: datetime | None = getattr(config, f"at_{n}")
        if moment is None:
            continue
        label = (getattr(config, f"event_{n}") or f"EVENT {n}").strip().upper()
        # A time in a DST gap resolves like zoneinfo's fold=0: the offset before the change.
        at = moment.replace(tzinfo=zone)
        found.append(Target(f"{label}@{moment.isoformat(timespec='minutes')}", label, at))
    return found


Phase = Literal["before", "today", "after"]


@dataclass(frozen=True, slots=True)
class Reading:
    target: Target
    phase: Phase
    seconds: int
    """Whole seconds to go (before) or since (today/after)."""
    days: int
    """Calendar days from today to the target's local date (negative after it)."""


def read(target: Target, now: datetime) -> Reading:
    local = now.astimezone(target.at.tzinfo)
    delta = (target.at - now).total_seconds()
    days = (target.at.date() - local.date()).days
    if delta > 0:
        return Reading(target, "before", int(delta + 0.999), days)
    phase: Phase = "today" if days == 0 else "after"
    return Reading(target, phase, int(-delta), days)


def split(seconds: int) -> tuple[int, int, int, int]:
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    return days, hours, minutes, secs


_REACHED: set[str] = set()
"""Target ids already announced in this process (settings saves replace the instance)."""


class CountdownApp(AppPlugin[CountdownConfig]):
    manifest = AppManifest(
        id="countdown",
        name="Countdown",
        description="Days, hours, minutes and seconds to named moments; several rotate. "
        "Raises 'countdown.reached' when one passes.",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.UTILITIES,
        icon_art=("#######", ".#...#.", "..#.#..", "...#...", "..#.#..", ".#####.", "#######"),
        min_width=32,
        min_height=16,
        refresh_interval=1.0,
        frame_interval=1.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
    )
    Config = CountdownConfig

    def __init__(self, config: CountdownConfig) -> None:
        super().__init__(config)
        self._zone = zoneinfo.ZoneInfo(config.timezone) if config.timezone else None
        self._ctx: AppContext | None = None
        self._state: dict[str, Any] = {"targets": []}

    def _targets(self, preferences: Preferences, now: datetime) -> list[Target]:
        zone = self._zone or preferences.localize(now).tzinfo or UTC
        return targets(self.config, zone)

    async def start(self, ctx: AppContext) -> None:
        self._ctx = ctx

    async def stop(self) -> None:
        self._ctx = None

    async def update(self, ctx: UpdateContext) -> None:
        readings = [read(t, ctx.now) for t in self._targets(ctx.preferences, ctx.now)]
        for r in readings:
            if r.phase == "before" or r.target.id in _REACHED:
                continue
            _REACHED.add(r.target.id)
            if self._ctx is not None and r.seconds <= REACHED_GRACE.total_seconds():
                self._ctx.emit_event(
                    "countdown.reached",
                    f"{r.target.label} NOW"[:48],
                    detail=r.target.at.strftime("%a %d %b %H:%M").upper(),
                    dedupe_key=f"countdown:{r.target.id}"[:80],
                )
        self._state = {
            "targets": [
                {
                    "id": r.target.id,
                    "label": r.target.label,
                    "at": r.target.at.isoformat(),
                    "phase": r.phase,
                    "seconds": r.seconds,
                    "days": r.days,
                }
                for r in readings
            ]
        }

    def state(self) -> dict[str, Any]:
        return dict(self._state)

    def _shown(self, now: datetime, preferences: Preferences) -> list[Reading]:
        readings = [read(t, now) for t in self._targets(preferences, now)]
        if self.config.after == "hide":
            readings = [r for r in readings if r.phase != "after"]
        return readings

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is not RenderProfile.MATRIX:
            self._render_hires(canvas, ctx)
            apply_burn_in_shift(canvas, ctx)
            return
        readings = self._shown(ctx.now, ctx.preferences)
        if not readings:
            body = draw_frame(canvas, ctx, title="COUNTDOWN", rule=STALE)
            draw_notice(canvas, body, "NO DATES", ["ADD ONE IN", "THE WEB UI"])
            return
        index = page_index(ctx.now, self.config.rotate_seconds, len(readings))
        reading = readings[index]
        at = reading.target.at
        layout = frame_layout(canvas.width, canvas.height)
        midnight = at.hour == at.minute == 0
        when_format = "%d %b" if layout.compact or midnight else "%d %b %H:%M"
        when = at.strftime("%a %d %b" if midnight and not layout.compact else when_format).upper()
        footer = at.strftime("%a %d %b %Y %H:%M").upper()
        if len(readings) > 1:
            footer = f"{index + 1}/{len(readings)}  {footer}"
        color = self.config.color
        rule = {"before": ACCENT, "today": GOOD, "after": LABEL}[reading.phase]
        body = draw_frame(
            canvas,
            ctx,
            title=reading.target.label,
            context="SINCE" if reading.phase == "after" else when,
            rule=rule,
            footer=footer,
        )
        if reading.phase == "today":
            draw_word(canvas, body.inset(2, 2), "TODAY", GOOD)
            return
        ink = color if reading.phase == "before" else scale(color, DIM)
        groups = self._groups(reading, wide=canvas.width >= WIDE)
        draw_hero(canvas, body, groups, ink, LABEL, labels=not layout.compact or body.height > 18)  # noqa: PLR2004

    def _render_hires(self, canvas: Canvas, ctx: RenderContext) -> None:
        """Large numbers and the other dates (``countdown_hires``)."""
        style = style_for(ctx)
        paper = ctx.profile is RenderProfile.EINK
        readings = self._shown(ctx.now, ctx.preferences)
        if not readings:
            body = draw_page(canvas, ctx, style, title="Countdown")
            draw_page_notice(canvas, style, body, "No dates yet", ["Add one in the web UI"])
            return
        index = 0 if paper else page_index(ctx.now, self.config.rotate_seconds, len(readings))
        current = readings[index]
        others = [r for r in readings if r is not current]
        body = draw_page(
            canvas,
            ctx,
            style,
            title=hires.label_text(current),
            context=f"{index + 1} of {len(readings)}" if len(readings) > 1 and not paper else "",
            footer=f"{current.target.at:%Z}".strip(),
            updated=self._as_of(ctx) if paper else None,
        )
        hires.draw(
            canvas,
            style,
            body,
            current,
            others=others,
            days_only=self.config.display == "days",
            colour=self.config.color,
        )

    def _as_of(self, ctx: RenderContext) -> datetime:
        """Paper's ``Updated`` stamp: the minute, or the local day when only days show."""
        if self.config.display == "days":
            local = ctx.preferences.localize(ctx.now)
            return local.replace(hour=0, minute=0, second=0, microsecond=0)
        return ctx.now.replace(second=0, microsecond=0)

    def next_change(self, ctx: RenderContext) -> datetime | None:
        """Paper: the next minute (or local midnight when only days are shown)."""
        if ctx.profile is not RenderProfile.EINK:
            return None
        if self.config.display == "days":
            local = ctx.preferences.localize(ctx.now)
            midnight = (local + timedelta(days=1)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            return midnight.astimezone(ctx.now.tzinfo)
        return next_minute(ctx.now)

    def _groups(self, reading: Reading, *, wide: bool) -> list[Group]:
        if self.config.display == "days":
            days = abs(reading.days)
            return [Group(str(days), "DAY" if days == 1 else "DAYS")]
        days, hours, minutes, secs = split(reading.seconds)
        groups = [Group(f"{hours:02d}", "HRS"), Group(f"{minutes:02d}", "MIN")]
        if days:
            groups.insert(0, Group(f"{days:02d}", "DAYS"))
        if wide or not days:
            groups.append(Group(f"{secs:02d}", "SEC"))
        return groups
