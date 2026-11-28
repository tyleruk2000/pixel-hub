"""Authentication for the management API: one admin password, cookie sessions."""

from pixelhub.auth.passwords import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH
from pixelhub.auth.service import (
    AuthError,
    AuthService,
    InvalidCredentialsError,
    RateLimitedError,
    SetupNotPendingError,
)

__all__ = [
    "MAX_PASSWORD_LENGTH",
    "MIN_PASSWORD_LENGTH",
    "AuthError",
    "AuthService",
    "InvalidCredentialsError",
    "RateLimitedError",
    "SetupNotPendingError",
]
