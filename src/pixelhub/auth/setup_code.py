"""The one-time code that proves the person setting PixelHub up can see its display or log."""

from __future__ import annotations

import hmac
import re
import secrets

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
"""No 0/O or 1/I: the code is read off an LED panel."""
LENGTH = 8


def new_setup_code() -> str:
    """Eight characters (40 bits) shown as ``XXXX-XXXX``."""
    raw = "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))
    return f"{raw[:4]}-{raw[4:]}"


def normalise(code: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", code.upper())


def code_matches(given: str, expected: str) -> bool:
    return hmac.compare_digest(normalise(given).encode(), normalise(expected).encode())
