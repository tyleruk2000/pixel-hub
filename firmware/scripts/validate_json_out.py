"""Validate the JSON documents the firmware's host tests built (written to
firmware/.pio/json-out/ by test_json) against protocol/v1/schemas.

Run after `pio test -e native`:
    uv run --no-project --with jsonschema python firmware/scripts/validate_json_out.py
"""

import json
import pathlib
import sys

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "protocol" / "v1" / "schemas"
OUT = ROOT / "firmware" / ".pio" / "json-out"

# built document -> schema
EXPECT = {
    "register-request.json": "register-request.json",
    "input.json": "input.json",
    "status.no-battery.json": "status.json",
}


def main() -> int:
    resources = []
    for path in SCHEMAS.glob("*.json"):
        schema = json.loads(path.read_text())
        resource = Resource.from_contents(schema)
        resources.append((path.name, resource))
        if "$id" in schema:
            resources.append((schema["$id"], resource))
    registry = Registry().with_resources(resources)
    failures = 0
    for doc_name, schema_name in EXPECT.items():
        doc_path = OUT / doc_name
        if not doc_path.exists():
            print(f"MISSING {doc_path} (run `pio test -e native` first)")
            failures += 1
            continue
        schema = json.loads((SCHEMAS / schema_name).read_text())
        validator = Draft202012Validator(schema, registry=registry)
        errors = list(validator.iter_errors(json.loads(doc_path.read_text())))
        for err in errors:
            print(f"FAIL {doc_name}: {err.json_path}: {err.message}")
        failures += len(errors)
        if not errors:
            print(f"ok   {doc_name} against {schema_name}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
