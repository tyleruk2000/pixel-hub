"""Build the F1 app's bundled data from OpenF1 and Jolpica (run by hand, rarely).

Writes:

* ``src/pixelhub/apps/f1/data/circuits.json`` - an outline per circuit of the current
  season: one timed lap of OpenF1 car locations, split at the lap's measured sector
  times, simplified with Ramer-Douglas-Peucker and normalised to 0..1000.
* ``src/pixelhub/providers/f1/data/session_sim.json.gz`` - the simulated session: a
  real race (OpenF1), with car locations thinned to one point every few seconds.
* ``src/pixelhub/providers/f1/data/season_sim.json`` - the recorded Jolpica season.

Polite by construction: one request at a time, 2.2 s apart (OpenF1 allows 30 a
minute), and ``--cache DIR`` keeps every response so re-runs fetch nothing.

    uv run python scripts/build_f1_data.py --cache /tmp/f1cache
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import hashlib
import json
import logging
from array import array
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from pixelhub.apps.f1.track import Point, Transform, rdp
from pixelhub.providers import USER_AGENT
from pixelhub.providers.f1.jolpica import BASE as JOLPICA
from pixelhub.providers.f1.openf1 import (
    FIRST_YEAR,
    Pacer,
    fetch_cars,
    fetch_payload,
    get_records,
)
from pixelhub.providers.f1.recording import (
    CarPositions,
    WireLap,
    WireLocation,
    WireSession,
    build_recording,
    to_compact,
)

ROOT = Path(__file__).resolve().parent.parent
CIRCUITS = ROOT / "src/pixelhub/apps/f1/data/circuits.json"
SIM_SESSION = ROOT / "src/pixelhub/providers/f1/data/session_sim.json.gz"
SIM_SEASON = ROOT / "src/pixelhub/providers/f1/data/season_sim.json"
EPSILON = 5.0
"""RDP tolerance in outline units (0.5 % of the circuit's size)."""
SIM_CAR_STEP = 4
"""Keep one car location in this many seconds in the bundled session."""

log = logging.getLogger("build_f1_data")


class CachingTransport(httpx.AsyncBaseTransport):
    """Serves repeated GETs from ``cache`` (a directory) instead of the network."""

    def __init__(self, cache: Path | None) -> None:
        self._inner = httpx.AsyncHTTPTransport(retries=2)
        self._cache = cache

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        path = None
        if self._cache is not None:
            path = self._cache / hashlib.sha256(str(request.url).encode()).hexdigest()
            if path.is_file():
                status, _, body = path.read_bytes().partition(b"\n")
                return httpx.Response(int(status), content=body, request=request)
        response = await self._inner.handle_async_request(request)
        body = await response.aread()
        if path is not None and response.status_code in (200, 404):
            path.write_bytes(str(response.status_code).encode() + b"\n" + body)
        return httpx.Response(response.status_code, content=body, request=request)


async def jolpica(client: httpx.AsyncClient, path: str) -> Any:  # noqa: ANN401 - raw JSON
    response = await client.get(f"{JOLPICA}/{path}.json")
    response.raise_for_status()
    await asyncio.sleep(0.5)
    return _strip_urls(response.json())


def _strip_urls(value: Any) -> Any:  # noqa: ANN401 - raw JSON
    """Drop Wikipedia links etc.: not used, and they double the file size."""
    if isinstance(value, dict):
        return {k: _strip_urls(v) for k, v in value.items() if k != "url"}
    if isinstance(value, list):
        return [_strip_urls(v) for v in value]
    return value


async def race_sessions(client: httpx.AsyncClient, year: int, pacer: Pacer) -> list[WireSession]:
    sessions = await get_records(
        client, "sessions", WireSession, f"year={year}&session_name=Race", pacer=pacer
    )
    return sorted((s for s in sessions if not s.is_cancelled), key=lambda s: s.date_start)


async def outline(
    client: httpx.AsyncClient, session: WireSession, circuit_id: str, name: str, pacer: Pacer
) -> dict[str, Any] | None:
    """One circuit's outline from the fastest complete lap of ``session``."""
    key = f"session_key={session.session_key}"
    laps = [
        lap
        for lap in await get_records(client, "laps", WireLap, key, pacer=pacer)
        if lap.date_start
        and lap.lap_duration
        and lap.duration_sector_1
        and lap.duration_sector_2
        and lap.duration_sector_3
    ]
    if not laps:
        log.warning("%s: no complete lap in session %s", circuit_id, session.session_key)
        return None
    lap = min(laps, key=lambda lap: lap.lap_duration or 0)
    start = lap.date_start or datetime.min.replace(tzinfo=UTC)
    end = start + timedelta(seconds=lap.lap_duration or 0)
    sector_1, sector_2 = lap.duration_sector_1 or 0, lap.duration_sector_2 or 0
    samples = await get_records(
        client,
        "location",
        WireLocation,
        f"{key}&driver_number={lap.driver_number}"
        f"&date>={start:%Y-%m-%dT%H:%M:%S.%f}&date<={end:%Y-%m-%dT%H:%M:%S.%f}",
        pacer=pacer,
    )
    samples = [s for s in samples if (s.x, s.y) != (0, 0)]
    if len(samples) < 50:  # noqa: PLR2004
        log.warning("%s: only %d location samples", circuit_id, len(samples))
        return None
    raw: list[Point] = [(float(s.x), float(s.y)) for s in samples]
    transform = Transform.fit(raw)
    points = [transform.apply(x, y) for x, y in raw]
    s2_time = start + timedelta(seconds=sector_1)
    s3_time = s2_time + timedelta(seconds=sector_2)

    def nearest(at: datetime) -> int:
        return min(range(len(samples)), key=lambda i: abs((samples[i].date - at).total_seconds()))

    b2, b3 = nearest(s2_time), nearest(s3_time)
    parts = [points[: b2 + 1], points[b2 : b3 + 1], [*points[b3:], points[0]]]
    simplified = [rdp(part, EPSILON) for part in parts]
    merged = simplified[0][:-1]
    i2 = len(merged)
    merged += simplified[1][:-1]
    i3 = len(merged)
    merged += simplified[2][:-1]
    return {
        "circuit_id": circuit_id,
        "circuit_key": session.circuit_key,
        "name": name,
        "points": [[round(x), round(y)] for x, y in merged],
        "sectors": [i2, i3],
        "transform": {
            "x0": transform.x0,
            "y0": transform.y0,
            "scale": round(transform.scale, 6),
        },
        "source": f"OpenF1 session {session.session_key} ({session.year} "
        f"{session.circuit_short_name}), car {lap.driver_number} lap {lap.lap_number}",
    }


def thin(cars: CarPositions, every: int) -> CarPositions:
    """Keep every ``every``-th grid point."""
    points = []
    for number, packed in cars.points:
        values = array("h")
        values.frombytes(packed)
        kept = array("h")
        for i in range(0, len(values) // 2, every):
            kept += values[2 * i : 2 * i + 2]
        points.append((number, kept.tobytes()))
    return replace(cars, step=cars.step * every, points=tuple(points))


async def build(cache: Path | None, sim_session: int, pause: float) -> None:
    now = datetime.now(UTC)
    pacer = Pacer(pause)
    async with httpx.AsyncClient(
        transport=CachingTransport(cache), headers={"User-Agent": USER_AGENT}, timeout=60
    ) as client:
        season = {
            "schedule": await jolpica(client, "current"),
            "drivers": await jolpica(client, "current/driverstandings"),
            "teams": await jolpica(client, "current/constructorstandings"),
            "last": await jolpica(client, "current/last/results"),
        }
        SIM_SEASON.write_text(json.dumps(season, separators=(",", ":")) + "\n")
        year = int(season["schedule"]["MRData"]["RaceTable"]["season"])
        races = season["schedule"]["MRData"]["RaceTable"]["Races"]
        by_year = {
            y: await race_sessions(client, y, pacer) for y in range(year, FIRST_YEAR - 1, -1)
        }
        circuits = []
        for race in races:
            this = next(
                (s for s in by_year[year] if s.date_start.date().isoformat() == race["date"]), None
            )
            if this is None:
                log.warning("round %s: no OpenF1 session", race["round"])
                continue
            done = [
                s
                for y in sorted(by_year, reverse=True)
                for s in reversed(by_year[y])
                if s.circuit_key == this.circuit_key and s.date_end + timedelta(hours=2) < now
            ]
            if not done:
                log.warning("%s: no completed race at this circuit", race["Circuit"]["circuitId"])
                continue
            found = None
            for candidate in done:  # some sessions have no location data
                found = await outline(
                    client, candidate, race["Circuit"]["circuitId"], this.circuit_short_name, pacer
                )
                if found is not None:
                    break
            if found is not None:
                circuits.append(found)
                log.info("%s: %d points", found["circuit_id"], len(found["points"]))
        CIRCUITS.write_text(
            json.dumps(
                {
                    "attribution": "Outlines derived from OpenF1 car location data (openf1.org)",
                    "generated": now.date().isoformat(),
                    "circuits": circuits,
                },
                separators=(",", ":"),
            )
            + "\n"
        )
        [session] = await get_records(
            client, "sessions", WireSession, f"session_key={sim_session}", pacer=pacer
        )
        recording = build_recording(await fetch_payload(client, session, pacer))
        cars = thin(await fetch_cars(client, session, pacer), SIM_CAR_STEP)
        compact = to_compact(recording, cars)
        compact["attribution"] = (
            "Simulated data: a recorded real session from OpenF1 (openf1.org), trimmed"
        )
        raw = json.dumps(compact, separators=(",", ":")).encode()
        SIM_SESSION.write_bytes(gzip.compress(raw, mtime=0))
        log.info(
            "sim session %s: %d bytes JSON, %d gzipped; %d requests, %d bytes fetched",
            sim_session,
            len(raw),
            SIM_SESSION.stat().st_size,
            pacer.requests,
            pacer.bytes,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", type=Path, help="directory to keep responses in")
    parser.add_argument("--sim-session", type=int, default=11420, help="OpenF1 session_key")
    parser.add_argument(
        "--pause",
        type=float,
        default=2.2,
        help="seconds between requests (lower with a warm cache)",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if args.cache is not None:
        args.cache.mkdir(parents=True, exist_ok=True)
    asyncio.run(build(args.cache, args.sim_session, args.pause))


if __name__ == "__main__":
    main()
