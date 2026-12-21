"""The bridge's settings: one small JSON file, written by ``setup``.

Windows: ``%APPDATA%\\PixelHub\\Sim Bridge\\config.json`` (logs alongside);
elsewhere ``~/.config/pixelhub-sim-bridge/config.json``. The token is stored in
plain text in the owner's profile. POSIX saves use mode 0600; Windows files
inherit the containing directory's ACLs, which the bridge does not inspect or
change. The token can only send telemetry and can be revoked in PixelHub's
Settings → Sim bridge.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from pixelhub_bridge.throttle import Rates

TOKEN_PATTERN = re.compile(r"^phsb1_[A-Za-z0-9_-]{20,64}$")
DEFAULT_SIMS = ("iracing", "msfs")
SIM_CHOICES = (*DEFAULT_SIMS, "forza")


def config_dir() -> Path:
    if os.name == "nt" and (appdata := os.environ.get("APPDATA")):
        return Path(appdata) / "PixelHub" / "Sim Bridge"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "pixelhub-sim-bridge"


def default_path() -> Path:
    return config_dir() / "config.json"


@dataclass
class BridgeConfig:
    server_url: str = ""
    token: str = ""
    sims: list[str] = field(default_factory=lambda: list(DEFAULT_SIMS))
    telemetry_hz: float = 15.0
    standings_hz: float = 1.0
    transport: str = "auto"
    simconnect_dll: str | None = None
    log_file: str | None = None

    def validate(self) -> list[str]:
        problems: list[str] = []
        if not re.match(r"^https?://[^/\s]+", self.server_url):
            problems.append("server_url must look like http://pixelhub.local:8080")
        if not TOKEN_PATTERN.fullmatch(self.token):
            problems.append("token must be a bridge token from Settings > Sim bridge (phsb1_...)")
        if unknown := [s for s in self.sims if s not in SIM_CHOICES]:
            problems.append(f"unknown sims: {', '.join(unknown)}")
        if self.transport not in ("auto", "websocket", "http"):
            problems.append("transport must be auto, websocket or http")
        try:
            self.rates()
        except ValueError as exc:
            problems.append(str(exc))
        return problems

    def rates(self) -> Rates:
        return Rates(telemetry_hz=self.telemetry_hz, standings_hz=self.standings_hz)

    @classmethod
    def load(cls, path: Path) -> BridgeConfig:
        raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        known = {k: v for k, v in raw.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp: Path | None = None
        try:
            # Exclusive creation is private before writing, even with a permissive
            # umask. Keep the file beside its destination for atomic replacement.
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent, prefix=".tmp-", delete=False
            ) as stream:
                tmp = Path(stream.name)
                if sys.platform != "win32":
                    # Restore owner access if the umask removed it at creation.
                    os.fchmod(stream.fileno(), 0o600)
                stream.write(json.dumps(asdict(self), indent=2) + "\n")
            # Windows requires the temporary file to be closed before replacement.
            tmp.replace(path)
            tmp = None
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
