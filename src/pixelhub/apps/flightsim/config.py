"""Flight Simulator settings exposed through the app's web settings form."""

from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

Page = Literal["pfd", "progress", "map", "systems", "radios"]
PAGES: tuple[Page, ...] = get_args(Page)


class FlightSimConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    default_page: Page = Field(
        title="Default page", default="pfd", description="Page to open first"
    )
    show_landing_card: bool = Field(
        default=True, description="Show touchdown results for 10 seconds"
    )
    vatsim_cid: int | None = Field(
        title="VATSIM CID",
        default=None,
        gt=0,
        description="Optional VATSIM member ID. Takes precedence over callsign.",
    )
    vatsim_callsign: str | None = Field(
        title="VATSIM callsign",
        default=None,
        max_length=16,
        pattern=r"^[A-Za-z0-9-]*$",
        description="Optional callsign for VATSIM tracking when a member ID is absent.",
    )
    simbrief_username: str | None = Field(
        title="SimBrief username",
        default=None,
        max_length=64,
        description="Optional Navigraph alias. Import SimBrief plan sends it to SimBrief "
        "only when you request an import, even with simulated telemetry.",
    )

    @field_validator("vatsim_callsign", "simbrief_username")
    @classmethod
    def _blank_is_unset(cls, value: str | None) -> str | None:
        return value or None
