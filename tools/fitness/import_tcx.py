"""Read personal Strava TCX exports locally, then send only lap totals to a push key."""

from __future__ import annotations

import argparse
import getpass
import json
import math
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree as ET

NS = "{http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2}"
SPORT = {"Running": "Run", "Biking": "Ride", "Other": "Other"}
MAX_FILE = 32 * 1024 * 1024
MAX_SESSIONS = 80
MAX_AMOUNT = 10_000_000
ACCEPTED = 202


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args: object, **_kwargs: object) -> None:
        return None


def check_destination(url: str) -> None:
    parts = urlsplit(url)
    local = parts.scheme == "http" and parts.hostname in {"127.0.0.1", "localhost", "::1"}
    if (
        not parts.hostname
        or parts.username is not None
        or parts.query
        or parts.fragment
        or (parts.scheme != "https" and not local)
        or not re.fullmatch(r"/api/push/[a-z0-9][a-z0-9_-]{0,31}", parts.path)
    ):
        raise ValueError("Expected an HTTPS or loopback push URL.")


def _total(laps: list[ET.Element], field: str) -> float:
    values = [float(lap.findtext(NS + field) or "") for lap in laps]
    if not values or any(not math.isfinite(n) or n < 0 for n in values) or sum(values) > MAX_AMOUNT:
        raise ValueError("Bad or missing lap reading.")
    return sum(values)


def convert(paths: list[Path]) -> dict[str, list[dict[str, object]]]:
    sessions: dict[str, dict[str, object]] = {}
    for path in paths:
        with path.open("rb") as stream:
            raw = stream.read(MAX_FILE + 1)
        if len(raw) > MAX_FILE or b"\x00" in raw or b"<!DOCTYPE" in raw.upper():
            raise ValueError("Use plain UTF-8 TCX without a DTD, up to 32 MiB.")
        root = ET.fromstring(raw.decode("utf-8-sig"))  # noqa: S314 - bounded UTF-8 with DTDs rejected
        activities = root.findall(f"{NS}Activities/{NS}Activity")
        if (
            root.tag != NS + "TrainingCenterDatabase"
            or not activities
            or root.find(f"{NS}Activities/{NS}MultiSportSession") is not None
        ):
            raise ValueError("Expected individual TCX v2 activities.")
        for activity in activities:
            sport = SPORT.get(activity.get("Sport", ""))
            start = datetime.fromisoformat(activity.findtext(NS + "Id") or "")
            if sport is None or start.tzinfo is None:
                raise ValueError("Unknown sport or missing time zone.")
            at = start.astimezone(UTC).isoformat()
            laps = activity.findall(NS + "Lap")
            entry: dict[str, object] = {
                "at": at,
                "sport": sport,
                "metres": _total(laps, "DistanceMeters"),
                "seconds": _total(laps, "TotalTimeSeconds"),
            }
            if at in sessions and sessions[at] != entry:
                raise ValueError("Conflicting sessions at the same time.")
            sessions[at] = entry
    if not 1 <= len(sessions) <= MAX_SESSIONS:
        raise ValueError("Supply 1-80 distinct activities.")
    return {"activities": list(sessions.values())}


def _send(url: str, data: dict[str, list[dict[str, object]]]) -> None:
    check_destination(url)
    payload = json.dumps({"data": data, "ttl": 7 * 86400}, allow_nan=False).encode()
    token = getpass.getpass("PixelHub push token: ").strip()
    if not token:
        raise ValueError("A token is required.")
    req = Request(  # noqa: S310 - HTTPS or loopback validated above
        url,
        headers={"X-PixelHub-Token": token, "Content-Type": "application/json"},
        data=payload,
    )
    with build_opener(NoRedirect).open(req, timeout=12) as reply:
        if reply.status != ACCEPTED:
            raise ValueError("Push refused.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Scoped PixelHub push URL")
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        check_destination(args.url)
        data = convert(args.files)
        _send(args.url, data)
    except (OSError, ValueError, ET.ParseError, OverflowError, EOFError):
        sys.stderr.write("Import not confirmed. Check TCX files, URL and push token.\n")
        return 1
    sys.stdout.write(f"Imported {len(data['activities'])} distinct sessions.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
