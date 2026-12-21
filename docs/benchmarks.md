# Benchmarks

`scripts/benchmark.py` measures a PixelHub install and prints a Markdown
report: start-up time to the first frame, memory (RSS), idle CPU, and the time
each built-in app's `render()` takes per frame. Data providers use their
simulated sources unless `--live` is given. A simulated run is marked `SIM`.
Only completed renders count. An incomplete row gives the number of samples
collected and requested. Without samples the three timings show `--`.
A degraded app can still render a setup screen, so check its configuration
before comparing that timing with a populated display.

```bash
uv run python scripts/benchmark.py                          # in a checkout
sudo -u pixelhub /opt/pixelhub/venv/bin/python scripts/benchmark.py   # on an installed Pi
```

Options: `--idle-seconds` (default 10), `--renders` per app (default 50),
`--width`/`--height` (default 128×64), `--live`.

What it does not measure: the LED panel driver (its refresh thread, `SetImage`
and `SwapOnVSync` cost, refresh rate). Those need a real panel.

## Raspberry Pi Zero 2 W (reference build)

**Not yet measured.** No figures are claimed for any Raspberry Pi until the
tool has been run on one; please contribute a report.

## Development container, not a Pi

Recorded on 2026-11-29 only to show the tool works. These numbers say nothing
about a Raspberry Pi: the container has a fast x86-64 CPU and 16 GB of RAM.

```
Machine: x86_64; 4 CPU(s); 16087 MB RAM; Linux 6.18.44-fc-v880; Python 3.13.18
Data: simulated providers
```

| Measure | Value |
|---|---|
| Start-up to `/api/health` | 0.66 s |
| Start-up to first frame | 0.71 s |
| RSS after start-up | 62.8 MB |
| Idle CPU (no clients, 10 s) | 0.2 % of one core |
| RSS after idle period | 62.8 MB |

Render time per frame at 128x64 (`render()` only):

| App | Frames | Median | p95 | Max |
|---|---|---|---|---|
| clock | 50 | 0.24 ms | 0.33 ms | 0.48 ms |
| weather | 50 | 0.24 ms | 0.53 ms | 0.69 ms |
| metar | 50 | 0.21 ms | 0.41 ms | 0.48 ms |
| hf-conditions | 50 | 0.52 ms | 0.74 ms | 0.89 ms |
| testpattern | 50 | 0.03 ms | 0.04 ms | 0.07 ms |
