"""Change-based, rate-limited sending: what keeps the bridge cheap on the gaming PC and
polite to a Raspberry Pi.

Per kind: send when the data changed and at least ``min_interval`` passed since
the last send; send anyway every ``keepalive`` seconds so the server knows the
sim is still there (its data goes stale after 5 s). Events always pass.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pixelhub_bridge.protocol import Kind, Sample


@dataclass(frozen=True, slots=True)
class Rates:
    telemetry_hz: float = 15.0
    standings_hz: float = 1.0
    session_s: float = 1.0
    keepalive_s: float = 1.0
    session_keepalive_s: float = 30.0
    status_keepalive_s: float = 5.0

    def __post_init__(self) -> None:
        if not 0.5 <= self.telemetry_hz <= 30:
            raise ValueError("telemetry_hz must be between 0.5 and 30")
        if not 0.1 <= self.standings_hz <= 2:
            raise ValueError("standings_hz must be between 0.1 and 2")

    def interval(self, kind: Kind) -> float:
        return {
            "telemetry": 1 / self.telemetry_hz,
            "standings": 1 / self.standings_hz,
            "session": self.session_s,
            "status": 0.5,
            "event": 0.0,
        }[kind]

    def keepalive(self, kind: Kind) -> float:
        return {
            "telemetry": self.keepalive_s,
            "standings": 5.0,
            "session": self.session_keepalive_s,
            "status": self.status_keepalive_s,
            "event": 0.0,
        }[kind]


@dataclass
class Throttle:
    rates: Rates = field(default_factory=Rates)
    _last_sent: dict[tuple[str, str], tuple[float, object]] = field(default_factory=dict)
    sent: int = 0
    skipped: int = 0

    def admit(self, sample: Sample) -> bool:
        if sample.kind == "event":
            self.sent += 1
            return True
        key = (sample.sim, sample.kind)
        last = self._last_sent.get(key)
        if last is not None:
            at, data = last
            elapsed = sample.at - at
            changed = data != sample.data
            if elapsed + 1e-3 < self.rates.interval(sample.kind) or (
                not changed and elapsed < self.rates.keepalive(sample.kind)
            ):
                self.skipped += 1
                return False
        self._last_sent[key] = (sample.at, sample.data)
        self.sent += 1
        return True

    def forget(self, sim: str) -> None:
        """The sim closed: its next data is sent at once."""
        self._last_sent = {k: v for k, v in self._last_sent.items() if k[0] != sim}
