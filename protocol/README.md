# Display protocol artefacts

Machine-readable companions to [docs/display-protocol.md](../docs/display-protocol.md).

- `v1/schemas/` — JSON Schema (2020-12) for every JSON message: HTTP bodies
  and WebSocket text messages. Hand-maintained.
- `v1/examples/` — one valid document per message type. Generated.
- `v1/vectors/` — pixel-format, compression and push-message test vectors with
  `manifest.json` and a [README](v1/vectors/README.md) listing each file. Generated.

Regenerate with `uv run python scripts/gen_protocol_vectors.py`; check with
`uv run pytest tests/protocol -q --confcutdir=tests/protocol`. The generator
imports nothing from `pixelhub`, so the vectors only change when the spec does.
