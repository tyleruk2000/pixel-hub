"""Deterministic pseudo-randomness for animations: the same inputs give the same frame.

``unit(*keys)`` hashes integers (a star's index, a launch number, a cycle count) to a
float in [0, 1) with the SplitMix64 finaliser. Unlike ``hash()`` it does not change
between runs, so golden tests can pin any frame.
"""

from __future__ import annotations

MASK = (1 << 64) - 1


def mix(value: int) -> int:
    """SplitMix64's finaliser: a 64-bit avalanche of ``value``."""
    z = (value + 0x9E3779B97F4A7C15) & MASK
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
    return z ^ (z >> 31)


def unit(*keys: int) -> float:
    """A float in [0, 1) determined by ``keys``."""
    state = 0
    for key in keys:
        state = mix(state ^ (key & MASK))
    return state / 2.0**64
