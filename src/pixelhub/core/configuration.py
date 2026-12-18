"""Translate stored settings into validated models, preferences and API errors."""

from __future__ import annotations

import logging
import zoneinfo
from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import BaseModel, ValidationError

from pixelhub.sdk import Location, Preferences

if TYPE_CHECKING:
    from pixelhub.settings import GeneralSettings

log = logging.getLogger(__name__)
M = TypeVar("M", bound=BaseModel)


def preferences_from(general: GeneralSettings) -> Preferences:
    loc = general.location
    location = (
        Location(loc.name, loc.latitude, loc.longitude)
        if loc.latitude is not None and loc.longitude is not None
        else None
    )
    return Preferences(
        timezone=zoneinfo.ZoneInfo(general.timezone) if general.timezone else None,
        hour_format=general.hour_format,
        units=general.units,
        location=location,
    )


def load_setting(stored: dict[str, Any], key: str, model: type[M]) -> M:
    raw = stored.get(key)
    if raw is None:
        return model()
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        log.warning("stored %s settings are invalid, using defaults: %s", key, exc)
        return model()


def config_errors(exc: ValidationError, prefix: tuple[str | int, ...]) -> list[dict[str, Any]]:
    return [
        {"loc": [*prefix, *error["loc"]], "msg": error["msg"], "type": error["type"]}
        for error in exc.errors()
    ]


def stored_config(config: BaseModel) -> dict[str, Any]:
    """Only values that differ from the defaults are stored, so new defaults apply later."""
    return config.model_dump(mode="json", exclude_defaults=True)
