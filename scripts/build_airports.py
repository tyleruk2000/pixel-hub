"""Build the airport board's bundled airport table from OurAirports (run by hand, rarely).

OurAirports (https://ourairports.com/data/) releases its data into the public domain.
This keeps large and medium airports that have an ICAO code: ICAO, IATA, name,
municipality, position, elevation and the true headings of open runways (for the
EST runway-in-use guess). Writes ``src/pixelhub/providers/data/airports.tsv.gz``.

    uv run python scripts/build_airports.py airports.csv runways.csv

Download the two CSV files from https://davidmegginson.github.io/ourairports-data/.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import math
import re
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "src/pixelhub/providers/data/airports.tsv.gz"
KEPT_TYPES = {"large_airport", "medium_airport"}
ICAO = re.compile(r"^[A-Z]{4}$")
IATA = re.compile(r"^[A-Z]{3}$")
MIN_RUNWAY_FT = 3000
"""Shorter strips are not where airliners land."""
HARD = ("ASP", "CON", "PEM", "BIT", "TAR", "PAV", "COP")


def _heading(row: dict[str, str]) -> float | None:
    """The low end's true heading, from the file or from the two thresholds."""
    if row["le_heading_degT"]:
        return float(row["le_heading_degT"]) % 360.0
    try:
        la1, lo1 = float(row["le_latitude_deg"]), float(row["le_longitude_deg"])
        la2, lo2 = float(row["he_latitude_deg"]), float(row["he_longitude_deg"])
    except ValueError:
        return None
    p1, p2, dl = math.radians(la1), math.radians(la2), math.radians(lo2 - lo1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360.0


def runways(path: Path) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    with path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["closed"] == "1" or not row["le_ident"] or not row["he_ident"]:
                continue
            if int(row["length_ft"] or 0) < MIN_RUNWAY_FT:
                continue
            if not row["surface"].upper().startswith(HARD):
                continue
            heading = _heading(row)
            if heading is None:
                continue
            out[row["airport_ident"]].append(f"{row['le_ident']}/{row['he_ident']}@{heading:.0f}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("airports", type=Path)
    parser.add_argument("runways", type=Path)
    args = parser.parse_args()
    strips = runways(args.runways)
    lines = []
    with args.airports.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            icao = row["icao_code"] or row["gps_code"]
            if row["type"] not in KEPT_TYPES or not ICAO.fullmatch(icao):
                continue
            iata = row["iata_code"] if IATA.fullmatch(row["iata_code"]) else ""
            fields = [
                icao,
                iata,
                row["name"].replace("\t", " "),
                row["municipality"].replace("\t", " "),
                f"{float(row['latitude_deg']):.4f}",
                f"{float(row['longitude_deg']):.4f}",
                row["elevation_ft"],
                " ".join(strips.get(row["ident"], [])),
            ]
            lines.append("\t".join(fields))
    lines.sort()
    header = "# OurAirports (public domain), large and medium airports with an ICAO code\n"
    OUT.write_bytes(gzip.compress((header + "\n".join(lines) + "\n").encode(), mtime=0))
    print(f"wrote {OUT} ({len(lines)} airports, {OUT.stat().st_size} bytes)")  # noqa: T201


if __name__ == "__main__":
    main()
