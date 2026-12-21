"""Portable dashboard layouts. No free text, URLs, state, grants or caller-defined sources."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from pixelhub.dashboards.model import (
    MAX_PAGES,
    MAX_PORTRAIT_ROWS,
    MAX_ROWS,
    MAX_WIDGETS,
    MIN_ROWS,
    Accent,
    Appearance,
    DashboardBody,
    Page,
    Rect,
    Theme,
    Widget,
)

# Only read-only widget types with a predetermined local binding are portable.
_BINDINGS: dict[str, str | None] = {
    "note": None,
    "clock.digital": None,
    "clock.analog": None,
    "clock.word": None,
    "clock.world": "world_clocks",
    "weather.now": "weather",
    "weather.hourly": "weather",
    "weather.days": "weather",
    "sun.moon": "sun_moon",
    "aircraft": "aircraft",
    "airport.board": "airport_board",
    "rail.departures": "uk_rail",
    "tfl.departures": "tfl",
    "f1": "f1",
    "satellite.passes": "satellites",
    "hf.bands": "hf-conditions",
}


class _Portable(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PresetWidget(_Portable):
    type: str
    landscape: Rect
    portrait: Rect | None = None
    accent: Accent | None = None

    @field_validator("type")
    @classmethod
    def _portable(cls, value: str) -> str:
        if value not in _BINDINGS:
            raise ValueError("unsupported shared widget")
        return value


class PresetPage(_Portable):
    rows: int = Field(ge=MIN_ROWS, le=MAX_ROWS)
    widgets: tuple[PresetWidget, ...] = Field(max_length=MAX_WIDGETS)

    def build(self, number: int) -> Page:
        widgets = tuple(
            Widget(
                id=f"w{number}x{i}",
                type=w.type,
                app=_BINDINGS[w.type],
                landscape=w.landscape,
                portrait=w.portrait,
                appearance=Appearance(accent=w.accent),
            )
            for i, w in enumerate(self.widgets, 1)
        )
        return Page(
            id=f"p{number}",
            name=f"Page {number}",
            rows=self.rows,
            portrait="custom" if any(w.portrait for w in widgets) else "auto",
            widgets=widgets,
        )

    @model_validator(mode="after")
    def _check_geometry(self) -> Self:
        # Use the regular dashboard rules for both layouts before a preview reaches the UI.
        self.build(1)
        if any(
            w.portrait and w.portrait.y + w.portrait.h > MAX_PORTRAIT_ROWS for w in self.widgets
        ):
            raise ValueError("upright widget exceeds the page")
        return self


class LayoutPreset(_Portable):
    format: Literal["pixelhub-layout"]
    version: int = Field(strict=True, ge=1, le=1)
    theme: Theme
    accent: Accent | None = None
    pages: tuple[PresetPage, ...] = Field(min_length=1, max_length=MAX_PAGES)

    def preview(self) -> DashboardBody:
        return DashboardBody(
            name="Shared layout",
            theme=self.theme,
            appearance=Appearance(accent=self.accent),
            pages=tuple(page.build(i) for i, page in enumerate(self.pages, 1)),
        )


def export_preset(body: DashboardBody) -> LayoutPreset:
    return LayoutPreset(
        format="pixelhub-layout",
        version=1,
        theme=body.theme,
        accent=body.appearance.accent,
        pages=tuple(
            PresetPage(
                rows=page.rows,
                widgets=tuple(
                    PresetWidget(
                        type=w.type if w.type in _BINDINGS else "note",
                        landscape=w.landscape,
                        portrait=w.portrait if page.portrait == "custom" else None,
                        accent=w.appearance.accent,
                    )
                    for w in page.widgets
                ),
            )
            for page in body.pages
        ),
    )


class GalleryEntry(_Portable):
    name: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1, max_length=200)

    preset: LayoutPreset

    @field_validator("name", "description")
    @classmethod
    def _label(cls, text: str) -> str:
        if not text.isprintable() or not text.strip():
            raise ValueError("A printable label is required.")
        return text.strip()


def _entry(
    name: str, description: str, theme: Theme, *tiles: tuple[str, int, int, int, int]
) -> GalleryEntry:
    page = PresetPage(
        rows=8,
        widgets=tuple(
            PresetWidget(type=kind, landscape=Rect(x=x, y=y, w=w, h=h))
            for kind, x, y, w, h in tiles
        ),
    )
    return GalleryEntry(
        name=name,
        description=description,
        preset=LayoutPreset(format="pixelhub-layout", version=1, theme=theme, pages=(page,)),
    )


GALLERY = (
    _entry(
        "Orbit watch",
        "Follow satellite passes, daylight and radio conditions alongside the clock.",
        "amber",
        ("satellite.passes", 0, 0, 7, 5),
        ("sun.moon", 7, 0, 5, 5),
        ("hf.bands", 0, 5, 7, 3),
        ("clock.digital", 7, 5, 5, 3),
    ),
    _entry(
        "Garden planner",
        "Check the next few hours against the five-day outlook and sunset.",
        "paper",
        ("weather.now", 0, 0, 4, 4),
        ("weather.hourly", 4, 0, 8, 4),
        ("sun.moon", 0, 4, 4, 4),
        ("weather.days", 4, 4, 8, 4),
    ),
    _entry(
        "Tower view",
        "Give the aircraft tracker most of the screen, with airport times on the right.",
        "oled",
        ("aircraft", 0, 0, 8, 8),
        ("clock.digital", 8, 0, 4, 2),
        ("airport.board", 8, 2, 4, 6),
    ),
    _entry(
        "Clock studio",
        "A minimal clock wall with three local faces. Works without data providers.",
        "instrument",
        ("clock.analog", 0, 0, 6, 8),
        ("clock.digital", 6, 0, 6, 3),
        ("clock.word", 6, 3, 6, 5),
    ),
)
