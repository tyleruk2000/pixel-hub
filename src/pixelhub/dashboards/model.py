"""Dashboards: browser layouts of widgets fed by app ``state()`` (never frames).

A dashboard has pages; a page is a 12-column grid (``rows`` tall) in landscape and a
6-column grid in portrait. Every widget has a landscape rectangle and, on pages whose
portrait layout is ``custom``, a portrait one; ``auto`` pages derive portrait from
landscape in the browser (reading order, area kept). The widget catalogue lives in the
frontend: the server checks only the shape of a widget (its type name, the app it
reads, bounded JSON options) and which apps a dashboard needs streamed.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from pixelhub.sdk.manifest import APP_ID_PATTERN

COLUMNS = 12
"""Landscape grid width."""
PORTRAIT_COLUMNS = 6
MIN_ROWS = 2
MAX_ROWS = 24
MAX_PORTRAIT_ROWS = 96
MAX_PAGES = 12
MAX_WIDGETS = 48
MAX_DASHBOARDS = 32
MAX_OPTIONS_BYTES = 6 * 1024
MAX_SOURCE_ID_LENGTH = 40
MAX_STACK_CHILDREN = 8
MIN_STACK_INTERVAL_S = 3
MAX_STACK_INTERVAL_S = 300
SYSTEM_SOURCE = "@system"
"""A pseudo-app: host figures (CPU, memory, disk, uptime); never on public dashboards."""

DashboardId = Annotated[str, StringConstraints(pattern=r"^db_[a-z0-9]{6,24}$")]
WidgetId = Annotated[str, StringConstraints(pattern=r"^w[a-z0-9]{1,23}$")]
PageId = Annotated[str, StringConstraints(pattern=r"^p[a-z0-9]{1,23}$")]
WidgetType = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")]
SourceId = Annotated[
    str,
    StringConstraints(
        pattern=rf"(?:{APP_ID_PATTERN[1:-1]}|@system)", max_length=MAX_SOURCE_ID_LENGTH
    ),
]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]

Theme = Literal["instrument", "oled", "paper", "amber"]
Accent = Literal["amber", "green", "cyan", "red", "violet", "ink"]
Density = Literal["comfortable", "compact"]
Access = Literal["private", "public"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Rect(_Model):
    """Grid cells: ``x``/``y`` from the top left, ``w``/``h`` in cells."""

    x: int = Field(ge=0, le=COLUMNS - 1)
    y: int = Field(ge=0, le=MAX_PORTRAIT_ROWS - 1)
    w: int = Field(ge=1, le=COLUMNS)
    h: int = Field(ge=1, le=MAX_PORTRAIT_ROWS)

    def fits(self, columns: int, rows: int) -> bool:
        return self.x + self.w <= columns and self.y + self.h <= rows


class Appearance(_Model):
    """Overrides; ``None`` inherits (dashboard → page → widget)."""

    accent: Accent | None = None
    density: Density | None = None
    frame: bool | None = Field(default=None, description="Draw the widget's hairline frame")
    title: bool | None = Field(default=None, description="Show the widget's title strip")


def _check_options(options: dict[str, Any]) -> dict[str, Any]:
    if len(json.dumps(options, separators=(",", ":"))) > MAX_OPTIONS_BYTES:
        raise ValueError(f"options must be at most {MAX_OPTIONS_BYTES} bytes as JSON")
    return options


class WidgetContent(_Model):
    id: WidgetId
    type: WidgetType
    app: SourceId | None = Field(default=None, description="The app whose state it shows")
    title: str | None = Field(default=None, max_length=60)
    options: dict[str, Any] = Field(default_factory=dict)
    appearance: Appearance = Field(default_factory=Appearance)

    _options = field_validator("options")(_check_options)


class StackChild(WidgetContent):
    """A widget in a stack occupies its parent's cell."""

    @field_validator("type")
    @classmethod
    def _not_stack(cls, value: str) -> str:
        if value == "stack":
            raise ValueError("stacks cannot be nested")
        return value


class Widget(WidgetContent):
    landscape: Rect
    portrait: Rect | None = Field(
        default=None, description="Custom portrait layout only; None is placed automatically"
    )
    children: tuple[StackChild, ...] = Field(default=(), max_length=MAX_STACK_CHILDREN)

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.landscape.x + self.landscape.w > COLUMNS:
            raise ValueError(f"landscape: the widget runs past column {COLUMNS}")
        if self.portrait is not None and self.portrait.x + self.portrait.w > PORTRAIT_COLUMNS:
            raise ValueError(f"portrait: the widget runs past column {PORTRAIT_COLUMNS}")
        if self.type == "stack":
            self._stack_shape()
        elif self.children:
            raise ValueError("only a stack can have children")
        return self

    def _stack_shape(self) -> None:
        if self.app is not None:
            raise ValueError("a stack reads apps through its children")
        if len({child.id for child in self.children}) != len(self.children):
            raise ValueError("child widget ids must be unique in a stack")
        if "interval_s" in self.options:
            interval = self.options["interval_s"]
            if (
                type(interval) is not int
                or not MIN_STACK_INTERVAL_S <= interval <= MAX_STACK_INTERVAL_S
            ):
                raise ValueError(
                    f"stack interval_s must be an integer from {MIN_STACK_INTERVAL_S} "
                    f"to {MAX_STACK_INTERVAL_S} seconds"
                )

    def sources(self) -> set[str]:
        return {widget.app for widget in (self, *self.children) if widget.app}


class Page(_Model):
    id: PageId
    name: Name
    rows: int = Field(default=8, ge=MIN_ROWS, le=MAX_ROWS, description="Landscape rows")
    portrait: Literal["auto", "custom"] = "auto"
    dwell_s: int | None = Field(default=None, ge=5, le=3600, description="None: the dashboard's")
    appearance: Appearance = Field(default_factory=Appearance)
    widgets: tuple[Widget, ...] = Field(default=(), max_length=MAX_WIDGETS)

    @model_validator(mode="after")
    def _layout(self) -> Self:
        ids = [w.id for w in self.widgets]
        if len(set(ids)) != len(ids):
            raise ValueError("widget ids must be unique on a page")
        for widget in self.widgets:
            if widget.landscape.y + widget.landscape.h > self.rows:
                raise ValueError(f"widget {widget.id} runs past row {self.rows}")
        _no_overlap([w.landscape for w in self.widgets], "landscape")
        if self.portrait == "custom":
            _no_overlap([w.portrait for w in self.widgets if w.portrait is not None], "portrait")
        return self


def _no_overlap(rects: list[Rect], layout: str) -> None:
    taken: set[tuple[int, int]] = set()
    for rect in rects:
        cells = {
            (x, y) for x in range(rect.x, rect.x + rect.w) for y in range(rect.y, rect.y + rect.h)
        }
        if cells & taken:
            raise ValueError(f"{layout}: widgets overlap at column {rect.x + 1}, row {rect.y + 1}")
        taken |= cells


class BurnIn(_Model):
    """Display care for OLED and always-on screens."""

    shift: bool = Field(default=True, description="Drift the page by a few pixels, slowly")
    dim_after_min: int = Field(default=0, ge=0, le=240, description="0: never dim when idle")
    night_screen: bool = Field(
        default=False, description="Black screen with a dim drifting clock during night mode"
    )


class DisplayOptions(_Model):
    rotate: bool = Field(default=False, description="Step through the pages by themselves")
    dwell_s: int = Field(default=30, ge=5, le=3600)
    header: bool = Field(default=True, description="Show the name, clock and link lamp")
    burn_in: BurnIn = Field(default_factory=BurnIn)


class DashboardBody(_Model):
    """What the editor sends and what a backup holds (no id, no token)."""

    name: Name
    theme: Theme = "instrument"
    appearance: Appearance = Field(default_factory=Appearance)
    display: DisplayOptions = Field(default_factory=DisplayOptions)
    access: Access = Field(
        default="private",
        description="private: signed in or the display link; public: anyone on the network",
    )
    public_control: bool = Field(
        default=False, description="Public viewers may press action buttons (signed in always may)"
    )
    pages: tuple[Page, ...] = Field(min_length=1, max_length=MAX_PAGES)

    @model_validator(mode="after")
    def _unique_pages(self) -> Self:
        ids = [p.id for p in self.pages]
        if len(set(ids)) != len(ids):
            raise ValueError("page ids must be unique")
        return self

    def sources(self) -> set[str]:
        return {s for page in self.pages for w in page.widgets for s in w.sources()}


class Dashboard(DashboardBody):
    id: DashboardId
    updated_at: AwareDatetime
    revision: int = Field(default=1, ge=1)


class StoredDashboard(_Model):
    """A row: the published dashboard and the editor's unpublished draft, if any."""

    dashboard: Dashboard
    draft: DashboardBody | None = None
    draft_saved_at: datetime | None = None


MAX_BROWSER_SCREENS = 32
BrowserId = Annotated[str, StringConstraints(pattern=r"^br_[a-z0-9]{6,24}$")]


class BrowserAssignment(_Model):
    """A browser address follows one published dashboard and optionally a stable page id."""

    name: Name
    group: str = Field(default="", max_length=40)
    dashboard_id: DashboardId
    page_id: PageId | None = None


class BrowserScreen(BrowserAssignment):
    id: BrowserId
    kind: Literal["browser"] = "browser"
    revision: int = Field(default=1, ge=1)

    def resolved(self, dashboard: Dashboard) -> Self:
        """A removed start page releases the pin. Reordering pages keeps it."""
        if self.page_id is None or any(p.id == self.page_id for p in dashboard.pages):
            return self
        return self.model_copy(update={"page_id": None, "revision": self.revision + 1})
