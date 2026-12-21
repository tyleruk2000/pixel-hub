"""Write protocol/sim-bridge/v1/messages.schema.json from the server's Pydantic models.

The models in ``pixelhub.integrations.simbridge.protocol`` are the source of
truth; ``tests/test_sim_bridge_protocol.py`` fails when the file is out of date,
and the bridge's tests validate what it sends against the file.
"""

from __future__ import annotations

import json
from pathlib import Path

from pixelhub.integrations.simbridge.protocol import json_schema

OUT = (
    Path(__file__).resolve().parent.parent
    / "protocol"
    / "sim-bridge"
    / "v1"
    / "messages.schema.json"
)


def render() -> str:
    return json.dumps(json_schema(), indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    OUT.write_text(render(), encoding="utf-8")
    print(f"wrote {OUT}")  # noqa: T201
