"""The iRacing app's settings, rendered as a form in the web UI."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Page = Literal["dash", "timing", "relative", "standings", "fuel", "session"]
PAGES: tuple[Page, ...] = ("dash", "timing", "relative", "standings", "fuel", "session")


def _all_pages() -> list[Page]:
    return list(PAGES)


class IRacingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pages: list[Page] = Field(
        default_factory=_all_pages,
        min_length=1,
        description="Pages to rotate through. While you drive, only the dash is shown "
        "unless 'Rotate while driving' is on.",
        json_schema_extra={"uniqueItems": True},
    )
    rotate_while_driving: bool = Field(
        default=False, description="Also rotate pages while on track (else the dash stays)."
    )
    page_seconds: int = Field(default=8, ge=3, le=120, description="Seconds per page.")
    class_only: bool = Field(
        default=True, description="Standings: only your class in multi-class races."
    )
    speed_unit: Literal["auto", "kph", "mph"] = Field(
        default="auto", description="Auto follows Settings → units."
    )
    fuel_unit: Literal["auto", "litres", "gallons"] = Field(default="auto")
    flag_cards: bool = Field(
        default=True, description="Show a full-screen card for a few seconds when a flag comes out."
    )
