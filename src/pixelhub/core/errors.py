"""Errors the hub and its services raise for the API to turn into responses."""

from __future__ import annotations

from typing import Any


class SettingsError(ValueError):
    """A change that validates on its own but cannot be applied (message is user-facing)."""


class ConfigInvalidError(ValueError):
    """Field-level validation errors, with ``loc`` relative to the request body."""

    def __init__(self, errors: list[dict[str, Any]]) -> None:
        super().__init__("invalid configuration")
        self.errors = errors


class RateLimitedError(RuntimeError):
    """Too many requests of one kind; try again after ``retry_after`` seconds."""

    def __init__(self, message: str, retry_after: float) -> None:
        super().__init__(message)
        self.retry_after = retry_after
