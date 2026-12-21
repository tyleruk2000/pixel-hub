"""The automation settings: playlists, schedule rules, event triggers, night mode and
the brightness schedule. Stored as one document under the ``automation`` key.

Cross-references (a rule naming a playlist, an item naming an app) are checked by
``reference_errors`` against what is installed, so the API can point at the field.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import date
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from pixelhub.sdk.events import EVENT_KIND_PATTERN, PRIORITIES, Priority
from pixelhub.sdk.manifest import APP_ID_PATTERN

MIN_DWELL_SECONDS = 5
MAX_DWELL_SECONDS = 24 * 3600
MAX_PLAYLIST_ITEMS = 50
MAX_PLAYLISTS = 20
MAX_RULES = 50
MAX_TRIGGERS = 30
MAX_BRIGHTNESS_POINTS = 12
MAX_SUN_OFFSET_MINUTES = 180
MAX_ANNOUNCE_SECONDS = 30
DEFAULT_PLAYLIST = "default"

AppId = Annotated[str, StringConstraints(pattern=APP_ID_PATTERN, max_length=40)]
ItemId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]
"""Ids of playlists, rules and triggers: chosen by the UI, stable across renames."""
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
TimeOfDay = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
"""Local wall-clock time ``HH:MM`` in the configured time zone."""
EventKind = Annotated[str, StringConstraints(pattern=EVENT_KIND_PATTERN, max_length=40)]
SunCondition = Literal["day", "night"]
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
WEEKDAYS: tuple[Weekday, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
"""Index = ``date.weekday()``."""


def minute_of_day(time: str) -> int:
    hours, minutes = time.split(":")
    return int(hours) * 60 + int(minutes)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PlaylistItem(_Model):
    app: AppId
    duration_s: int | None = Field(
        default=None,
        ge=MIN_DWELL_SECONDS,
        le=MAX_DWELL_SECONDS,
        description="Seconds on screen; null uses the playlist's default dwell",
    )


class Playlist(_Model):
    id: ItemId
    name: Name
    default_dwell_s: int = Field(default=30, ge=MIN_DWELL_SECONDS, le=MAX_DWELL_SECONDS)
    items: tuple[PlaylistItem, ...] = Field(default=(), max_length=MAX_PLAYLIST_ITEMS)


class PlaylistTarget(_Model):
    kind: Literal["playlist"] = "playlist"
    playlist: ItemId


class AppTarget(_Model):
    kind: Literal["app"] = "app"
    app: AppId


Target = Annotated[PlaylistTarget | AppTarget, Field(discriminator="kind")]


class ScheduleRule(_Model):
    """``days`` are the days a period *starts* on; an end at or before the start runs
    past midnight into the next day (an equal start and end means 24 hours)."""

    id: ItemId
    name: Name
    enabled: bool = True
    days: tuple[Weekday, ...] = Field(default=WEEKDAYS, min_length=1, max_length=7)
    start: TimeOfDay
    end: TimeOfDay
    target: Target
    start_date: date | None = Field(default=None, le=date(9998, 12, 31))
    end_date: date | None = None
    sun: SunCondition | None = None

    @model_validator(mode="after")
    def _distinct_days(self) -> Self:
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("Last date must be on or after the first date")
        if len(set(self.days)) != len(self.days):
            raise ValueError("each day may appear once")
        return self


class ShowAppAction(_Model):
    kind: Literal["app"] = "app"
    app: AppId | None = Field(default=None, description="Null shows the app that sent the event")


class AlertAction(_Model):
    kind: Literal["alert"] = "alert"


Action = Annotated[ShowAppAction | AlertAction, Field(discriminator="kind")]


class EventTrigger(_Model):
    """Which events interrupt the display, with what, and how often.

    Triggers are tried in order; the first enabled one that matches handles the event.
    """

    id: ItemId
    name: Name
    enabled: bool = True
    source: AppId | None = Field(default=None, description="Only events from this app; null: any")
    kind: EventKind | None = Field(default=None, description="Only events of this kind; null: any")
    min_priority: Priority = PRIORITIES["normal"]
    action: Action = Field(default_factory=ShowAppAction)
    hold_s: int = Field(default=30, ge=5, le=3600, description="Time on screen per event")
    max_hold_s: int = Field(
        default=300, ge=5, le=24 * 3600, description="Cap while repeats keep extending it"
    )
    cooldown_s: int = Field(
        default=60, ge=0, le=24 * 3600, description="After firing, new events are ignored"
    )
    debounce_s: int = Field(
        default=30,
        ge=0,
        le=3600,
        description="Repeats of the same event within this window never start a new interruption",
    )
    sun: SunCondition | None = None
    suppress_at_night: bool = Field(
        default=True, description="Ignore during night mode (critical events always show)"
    )
    days: tuple[Weekday, ...] = Field(
        default=WEEKDAYS,
        min_length=1,
        max_length=7,
        description="Only on these days (local time); with active_from/until, the days the "
        "window starts on",
    )
    active_from: TimeOfDay | None = Field(
        default=None, description="Only from this local time (with active_until); null: all day"
    )
    active_until: TimeOfDay | None = Field(
        default=None, description="Until this local time; at or before 'from' runs overnight"
    )
    announce_s: int = Field(
        default=0,
        ge=0,
        le=MAX_ANNOUNCE_SECONDS,
        description="Announce on the current screen for this long before switching, with "
        "Stay and Go now (0: switch at once; critical events never wait)",
    )
    until_clear: bool = Field(
        default=False,
        description="Only while it lasts: stay until the source says it is over (an event with "
        "clear, or of kind ends_kind), at most max_hold_s",
    )
    ends_kind: EventKind | None = Field(
        default=None,
        description="An event of this kind from the same source ends what this trigger shows",
    )

    @model_validator(mode="after")
    def _hold_within_cap(self) -> Self:
        if self.max_hold_s < self.hold_s:
            raise ValueError("max_hold_s must be at least hold_s")
        if len(set(self.days)) != len(self.days):
            raise ValueError("each day may appear once")
        if (self.active_from is None) != (self.active_until is None):
            raise ValueError("give both active_from and active_until, or neither")
        return self

    @property
    def windowed(self) -> bool:
        """Limited to some days or hours."""
        return self.active_from is not None or len(self.days) < len(WEEKDAYS)


class TakeoverSettings(_Model):
    """Global calm-takeover settings (per-trigger ones live on each trigger)."""

    min_gap_s: int = Field(
        default=0,
        ge=0,
        le=3600,
        description="Minimum time between two takeovers: later events wait (critical ones "
        "never do)",
    )


class NightMode(_Model):
    """Quiet hours, every day: dim the display and optionally show only a quiet app."""

    enabled: bool = False
    start: TimeOfDay = "23:00"
    end: TimeOfDay = "06:30"
    brightness: int | None = Field(
        default=15, ge=0, le=100, description="Brightness at night; null keeps the schedule's"
    )
    app: AppId | None = Field(default=None, description="Only this app at night; null: no change")


SunAnchor = Literal["time", "sunrise", "sunset"]


class BrightnessPoint(_Model):
    """From this moment each day the display runs at ``brightness``."""

    at: SunAnchor = "time"
    time: TimeOfDay = "07:00"
    """Used when ``at`` is ``time``."""
    offset_min: int = Field(
        default=0, ge=-MAX_SUN_OFFSET_MINUTES, le=MAX_SUN_OFFSET_MINUTES, description="Sun only"
    )
    brightness: int = Field(ge=0, le=100)


def _default_points() -> tuple[BrightnessPoint, ...]:
    return (
        BrightnessPoint(at="sunrise", brightness=80),
        BrightnessPoint(at="sunset", offset_min=30, brightness=15),
    )


class BrightnessSchedule(_Model):
    enabled: bool = False
    points: tuple[BrightnessPoint, ...] = Field(
        default_factory=_default_points, min_length=1, max_length=MAX_BRIGHTNESS_POINTS
    )

    @property
    def uses_sun(self) -> bool:
        return any(p.at != "time" for p in self.points)


def _default_playlists() -> tuple[Playlist, ...]:
    return (Playlist(id=DEFAULT_PLAYLIST, name="Default"),)


class AutomationSettings(_Model):
    playlists: tuple[Playlist, ...] = Field(
        default_factory=_default_playlists, max_length=MAX_PLAYLISTS
    )
    default: Target = Field(
        default_factory=lambda: AppTarget(app="clock"),
        description="Shown when no schedule rule applies",
    )
    rules: tuple[ScheduleRule, ...] = Field(default=(), max_length=MAX_RULES)
    """In priority order: the first enabled rule whose period contains now wins."""
    presets: tuple[ScheduleRule, ...] = Field(default=(), max_length=MAX_RULES)
    """Reusable copies. Only rules participate in playback."""
    triggers: tuple[EventTrigger, ...] = Field(default=(), max_length=MAX_TRIGGERS)
    takeovers: TakeoverSettings = Field(default_factory=TakeoverSettings)
    night: NightMode = Field(default_factory=NightMode)
    brightness: BrightnessSchedule = Field(default_factory=BrightnessSchedule)

    def usable(self, target: Target, available: Collection[str]) -> Playlist | str | None:
        """Resolve playable content identically for main, independent displays and drafts."""
        if isinstance(target, AppTarget):
            return target.app if target.app in available else None
        playlist = self.playlist(target.playlist)
        if playlist is None or not any(i.app in available for i in playlist.items):
            return None
        return playlist

    def playlist(self, playlist_id: str) -> Playlist | None:
        return next((p for p in self.playlists if p.id == playlist_id), None)


class StoredPin(_Model):
    """A manual "show now" choice (the ``pin`` key); ``app`` null means none."""

    app: AppId | None = None
    until: AwareDatetime | None = None
    """The schedule boundary it lasts until; null: until the schedule is resumed."""


Loc = list[str | int]


def reference_errors(
    settings: AutomationSettings,
    installed: set[str],
    *,
    has_location: bool,
    prefix: Loc | None = None,
) -> list[dict[str, Any]]:
    """Field errors (``loc`` from the request body, under ``prefix``) for duplicate ids
    and ids that point nowhere."""
    errors: list[dict[str, Any]] = []
    base: Loc = ["body", *(prefix or [])]

    def error(loc: Loc, msg: str) -> None:
        errors.append({"loc": [*base, *loc], "msg": msg, "type": "reference"})

    for section, ids in (
        ("playlists", [p.id for p in settings.playlists]),
        ("rules", [r.id for r in settings.rules]),
        ("presets", [r.id for r in settings.presets]),
        ("triggers", [t.id for t in settings.triggers]),
    ):
        for index, item_id in enumerate(ids):
            if item_id in ids[:index]:
                error([section, index, "id"], f"duplicate id {item_id!r}")
    playlists = {p.id for p in settings.playlists}

    def target(value: PlaylistTarget | AppTarget, loc: Loc) -> None:
        if isinstance(value, PlaylistTarget) and value.playlist not in playlists:
            error([*loc, "playlist"], f"no playlist {value.playlist!r}")
        if isinstance(value, AppTarget) and value.app not in installed:
            error([*loc, "app"], f"{value.app!r} is not installed")

    def app(value: str | None, loc: Loc) -> None:
        if value is not None and value not in installed:
            error(loc, f"{value!r} is not installed")

    for p, playlist in enumerate(settings.playlists):
        for i, item in enumerate(playlist.items):
            app(item.app, ["playlists", p, "items", i, "app"])
    target(settings.default, ["default"])
    for r, rule in enumerate(settings.rules):
        target(rule.target, ["rules", r, "target"])
    for r, rule in enumerate(settings.presets):
        target(rule.target, ["presets", r, "target"])
    for t, trigger in enumerate(settings.triggers):  # sources may be integrations: not checked
        if isinstance(trigger.action, ShowAppAction):
            app(trigger.action.app, ["triggers", t, "action", "app"])
    app(settings.night.app, ["night", "app"])
    if settings.brightness.enabled and not has_location:
        for b, point in enumerate(settings.brightness.points):
            if point.at != "time":
                error(
                    ["brightness", "points", b, "at"],
                    "sunrise and sunset need a location (Settings → Location)",
                )
    return errors
