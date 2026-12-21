"""Events apps raise for the scheduler: "an aircraft is overhead", "the race has started".

An app calls ``ctx.emit_event(...)`` (see ``AppContext``); the owner's event
triggers (Automation page) decide whether the display is interrupted, for how
long, and with what. The same model is accepted by ``POST /api/events``.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from pixelhub.sdk.manifest import APP_ID_PATTERN

PriorityName = Literal["low", "normal", "high", "critical"]

PRIORITIES: dict[PriorityName, int] = {"low": 10, "normal": 50, "high": 75, "critical": 100}
"""Named priorities; any integer 0-100 is accepted too."""

CRITICAL = 90
"""From this priority an event is critical: it preempts diagnostics and ignores quiet
hours and cooldowns."""

EVENT_KIND_PATTERN = r"^[a-z][a-z0-9]*(?:[-_.][a-z0-9]+)*$"
MAX_TITLE = 48
MAX_DETAIL = 96
MAX_HOLD_SECONDS = 3600


def _priority(value: object) -> object:
    if isinstance(value, str) and value in PRIORITIES:
        return PRIORITIES[value]
    return value


Priority = Annotated[
    int,
    BeforeValidator(_priority),
    Field(ge=0, le=100, description="0-100, or low (10), normal (50), high (75), critical (100)"),
]


def priority_name(priority: int) -> PriorityName:
    """The band a numeric priority falls in."""
    if priority >= CRITICAL:
        return "critical"
    if priority >= PRIORITIES["high"]:
        return "high"
    if priority >= PRIORITIES["normal"]:
        return "normal"
    return "low"


class AppEvent(BaseModel):
    """Something worth interrupting the display for. ``source`` is set by PixelHub."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: str = Field(
        pattern=APP_ID_PATTERN, max_length=40, description="App (or integration) id"
    )
    kind: str = Field(
        pattern=EVENT_KIND_PATTERN, max_length=40, description="What happened, e.g. 'overhead'"
    )
    priority: Priority = PRIORITIES["normal"]
    title: str = Field(min_length=1, max_length=MAX_TITLE, description="Shown large on alerts")
    detail: str | None = Field(default=None, max_length=MAX_DETAIL, description="Footer line")
    hold_s: int | None = Field(
        default=None,
        ge=1,
        le=MAX_HOLD_SECONDS,
        description="How long the event stays relevant; null uses the trigger's hold",
    )
    dedupe_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=80,
        description="Repeats with the same key extend one interruption instead of starting new "
        "ones; default: source, kind and title",
    )
    clear: bool = Field(
        default=False,
        description="The condition has ended (the aircraft has left): ends the interruption "
        "with the same dedupe key, shown, announced or queued, instead of starting one",
    )

    @property
    def key(self) -> str:
        return self.dedupe_key or f"{self.source}:{self.kind}:{self.title}"

    @property
    def critical(self) -> bool:
        return self.priority >= CRITICAL
