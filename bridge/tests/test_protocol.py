"""Everything the bridge sends validates against the schema generated from the server's
models (protocol/sim-bridge/v1), and the bundled server recordings are a fresh export."""

from __future__ import annotations

import gzip
import json
from functools import cache
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from pixelhub_bridge.protocol import Sample, Sequencer, clean, encode
from pixelhub_bridge.replay import export, write_recording
from pixelhub_bridge.throttle import Rates

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "protocol" / "sim-bridge" / "v1" / "messages.schema.json"
SERVER_DATA = ROOT / "src" / "pixelhub" / "integrations" / "simbridge" / "data"
RECORDING_RATES = Rates(telemetry_hz=2, standings_hz=0.5)


@cache
def validator() -> jsonschema.Draft202012Validator:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema)


@cache
def exported(sim: str, telemetry_hz: float) -> tuple[dict[str, Any], ...]:
    return tuple(export(sim, Rates(telemetry_hz=telemetry_hz)))


@pytest.mark.parametrize("sim", ["iracing", "msfs"])
def test_every_replayed_message_matches_the_schema(sim: str) -> None:
    messages = exported(sim, 15.0)
    kinds = {m["kind"] for m in messages}
    assert {"status", "telemetry", "session", "event"} <= kinds
    for message in messages:
        errors = sorted(validator().iter_errors(message), key=str)
        assert not errors, (message["kind"], [e.message for e in errors[:3]])
        assert len(encode(message)) < 64 * 1024


def test_the_schema_rejects_bad_messages() -> None:
    good = exported("iracing", 15.0)[1]
    assert validator().is_valid(good)
    for bad in (
        {**good, "v": 2},
        {**good, "sim": "rfactor"},
        {**good, "extra": 1},
        {k: v for k, v in good.items() if k != "seq"},
        {**good, "kind": "telemetry", "data": {"speed_mps": -5, "gear": 3, "rpm": 1}},
    ):
        assert not validator().is_valid(bad), bad


def test_sequence_numbers_increase_and_floats_are_clean() -> None:
    seq = Sequencer()
    a = seq.envelope(Sample("iracing", "event", {"type": "lap"}, 1.23456))
    b = seq.envelope(Sample("iracing", "event", {"type": "lap"}, 2.0))
    assert (a["seq"], b["seq"], a["t"]) == (0, 1, 1.235)
    assert clean({"x": float("nan"), "y": [1.23456, float("inf")]}) == {
        "x": None,
        "y": [1.235, None],
    }


@pytest.mark.parametrize(("sim", "name"), [("iracing", "iracing_race"), ("msfs", "msfs_flight")])
def test_the_server_recordings_are_a_fresh_export(sim: str, name: str, tmp_path: Path) -> None:
    out = tmp_path / f"{name}.jsonl.gz"
    write_recording(export(sim, RECORDING_RATES), out)
    bundled = SERVER_DATA / f"{name}.jsonl.gz"
    assert gzip.decompress(out.read_bytes()) == gzip.decompress(bundled.read_bytes()), (
        f"regenerate: pixelhub-sim-bridge export --sim {sim} --telemetry-hz 2 "
        f"--standings-hz 0.5 --out {bundled}"
    )
