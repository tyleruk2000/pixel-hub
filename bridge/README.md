# PixelHub Sim Bridge

Streams iRacing, Forza Motorsport and Microsoft Flight Simulator telemetry from a Windows gaming PC
to a PixelHub server. Setup, protocol, licensing and what has and has not been
verified are covered in the [Sim Bridge guide](../docs/sim-bridge.md).
To receive [Forza Motorsport Dash](../docs/forza.md), include `forza` when
setup asks for simulators. Direct and SimHub-forwarded UDP use local port 5300.

![SIM · Forza telemetry with speed, gear and best lap](../tests/golden/forza_race_800x480.png)

```console
> uv sync --extra iracing                    # pyirsdk, for iRacing
> uv run pixelhub-sim-bridge setup           # server address + bridge token
> uv run pixelhub-sim-bridge run
> uv run pixelhub-sim-bridge check           # what works on this PC
> uv run pixelhub-sim-bridge replay --sim iracing --stdout   # any OS, no sim needed
```

## Layout

| Module | Role |
|---|---|
| `sources/iracing.py`, `sources/iracing_normalise.py` | iRacing through pyirsdk (lazy import); SDK values to protocol messages |
| `sources/simconnect.py`, `sources/msfs.py` | A minimal `ctypes` SimConnect client against the owner's SimConnect.dll; MSFS definitions, normaliser, touchdown detector |
| `throttle.py` | Change-based, rate-limited sending with keepalives |
| `runner.py` | The poll loop: probe for a sim, read, throttle, number the messages |
| `transport.py` | Latest-wins mailbox, WebSocket with backoff, HTTP fallback |
| `synth.py`, `fakes.py`, `replay.py` | Deterministic synthetic sims, fakes of the SDK surfaces, replay and export |
| `config.py`, `discovery.py`, `cli.py` | Config file, optional mDNS, commands |

## Development

```console
$ uv sync
$ uv run pytest && uv run ruff check src tests && uv run ruff format --check src tests && uv run mypy
```

The server's simulation recordings are exports of the replay:

```console
$ uv run pixelhub-sim-bridge export --sim iracing --telemetry-hz 2 --standings-hz 0.5 \
    --out ../src/pixelhub/integrations/simbridge/data/iracing_race.jsonl.gz
$ uv run pixelhub-sim-bridge export --sim msfs --telemetry-hz 2 --standings-hz 0.5 \
    --out ../src/pixelhub/integrations/simbridge/data/msfs_flight.jsonl.gz
```

`tests/test_protocol.py` validates every replayed message against
`../protocol/sim-bridge/v1/messages.schema.json` (generated from the server's
models) and fails if those recordings are out of date.

MIT licensed, like PixelHub.
