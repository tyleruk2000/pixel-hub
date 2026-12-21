"""One-shot AI usage collectors. Python 3.11+, standard library only.

Read explicitly supplied command output or a documented reporting API. Send
only aggregate numbers to a scoped push key. See docs/ai-usage.md.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, TextIO
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

Report = dict[str, Any]
Fetch = Callable[[str, dict[str, str]], Report]
REMOTE = ("openai", "anthropic", "openrouter")
LOCAL = ("claude-5h", "claude-7d", "codex")
MAX_BYTES = 1_048_576
MAX_PAGES = 8
MAX_AMOUNT = 1e15
SUCCESS = 202


class NoRedirect(HTTPRedirectHandler):
    """Never forward a provider credential or push token to another URL."""

    def redirect_request(self, *_args: object, **_kwargs: object) -> None:
        return None


def check_destination(url: str) -> None:
    parts = urlsplit(url)
    loopback = parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1")
    if (
        not parts.hostname
        or parts.username is not None
        or parts.query
        or parts.fragment
        or (parts.scheme != "https" and not loopback)
        or not re.fullmatch(r"/api/push/[a-z0-9][a-z0-9_-]{0,31}", parts.path)
    ):
        raise ValueError("Use a scoped PixelHub HTTPS push URL without credentials.")


def request(url: str, headers: dict[str, str], body: bytes | None = None) -> Report:
    req = Request(url, headers=headers, data=body)  # noqa: S310 - validated HTTPS or loopback
    with build_opener(NoRedirect).open(req, timeout=12) as response:
        if body is not None and response.status != SUCCESS:
            raise ValueError("Push refused.")
        raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("Response too large.")
        report = json.loads(raw)
        if not isinstance(report, dict):
            raise TypeError("Expected JSON object.")
        return report


def number(value: object) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (float, int))
        or not 0 <= value <= MAX_AMOUNT
    ):
        raise ValueError("Expected a finite non-negative amount.")
    return float(value)


def _costs(source: str, page: Report) -> list[Decimal]:
    values = []
    for bucket in page["data"]:
        rows = (
            [bucket["cost"]] if source == "anthropic" else [r["amount"] for r in bucket["results"]]
        )
        for row in rows:
            if row["currency"].upper() != "USD":
                raise ValueError("Unsupported currency.")
            if source == "anthropic":
                values.append(Decimal(row["amount"]) / 100)
            else:
                values.append(Decimal(str(row["value"])))
    return values


def provider(source: str, key: str, now: datetime, fetch: Fetch) -> Report:
    """A UTC month for cost reports, lifetime purchased and used credits for OpenRouter."""
    headers = {"Authorization": f"Bearer {key}"}
    if source == "openrouter":
        data = fetch("https://openrouter.ai/api/v1/credits", headers)["data"]
        return {
            "provider": "OpenRouter",
            "used": number(data["total_usage"]),
            "limit": number(data["total_credits"]) or None,
            "unit": "credits",
        }
    start = now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start + timedelta(days=31)).replace(day=1)
    params: dict[str, str]
    if source == "anthropic":
        url = "https://api.anthropic.com/v1/organizations/analytics/cost"
        headers = {
            "x-api-key": key,
            "anthropic-version": "2026-10-21",
            "anthropic-beta": "analytics-usage-cost-2026-08-24",
        }
        params = {
            "starting_at": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "ending_at": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    elif source == "openai":
        url = "https://api.openai.com/v1/organization/costs"
        params = {
            "start_time": str(int(start.timestamp())),
            "end_time": str(int(now.timestamp())),
            "limit": "31",
        }
    else:
        raise ValueError("Unknown source.")
    values: list[Decimal] = []
    for _ in range(MAX_PAGES):
        page = fetch(f"{url}?{urlencode(params)}", headers)
        values.extend(_costs(source, page))
        if page.get("has_more") is False:
            break
        cursor = page.get("next_page")
        if not isinstance(cursor, str) or not cursor or cursor == params.get("page"):
            raise ValueError("Incomplete report.")
        params["page"] = cursor
    else:
        raise ValueError("Report exceeds page limit.")
    if not values:
        raise ValueError("No cost data reported.")
    return {
        "provider": "OpenAI" if source == "openai" else "Anthropic",
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "unit": "USD",
        "used": number(float(sum(values))),
        "limit": None,
    }


def _codex(stream: TextIO) -> Report:
    total = 0
    turns = 0
    sessions: set[str] = set()
    for line in stream:
        event = json.loads(line)
        if event["type"] == "thread.started":
            sessions.add(event["thread_id"])
        if event["type"] == "turn.completed":
            usage = event["usage"]
            total += int(number(usage["input_tokens"])) + int(number(usage["output_tokens"]))
            turns += 1
    if not turns:
        raise ValueError("No completed turns.")
    return {
        "provider": "Codex run",
        "unit": "tokens",
        "used": total,
        "sessions": len(sessions) or None,
        "cumulative": False,
    }


def local(source: str, stream: TextIO, now: datetime) -> Report:
    if source == "codex":
        return _codex(stream)
    window, hours, label = (
        ("five_hour", 5, "5h") if source == "claude-5h" else ("seven_day", 168, "7d")
    )
    record = json.load(stream).get("rate_limits", {}).get(window)
    if not record:
        raise ValueError("Requested rate limit not reported.")
    end = datetime.fromtimestamp(number(record["resets_at"]), UTC)
    start = end - timedelta(hours=hours)
    if not start <= now < end:
        raise ValueError("Stale quota.")
    return {
        "provider": f"Claude {label}",
        "unit": "%",
        "used": number(record["used_percentage"]),
        "limit": 100,
        "window": {"start": start.isoformat(), "end": end.isoformat()},
    }


def send(url: str, token: str, reading: Report) -> None:
    check_destination(url)
    payload = json.dumps({"data": reading, "ttl": 3600}, allow_nan=False).encode()
    result = request(url, {"X-PixelHub-Token": token, "Content-Type": "application/json"}, payload)
    if result.get("status") != "accepted":
        raise ValueError("Unconfirmed push.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=(*REMOTE, *LOCAL))
    parser.add_argument("push_url", help="https://hub.example/api/push/key-id")
    parser.add_argument(
        "--secrets-fd",
        type=int,
        help="Read push token then optional API key from a separate pipe, one per line",
    )
    args = parser.parse_args()
    try:
        check_destination(args.push_url)
        remote = args.source in REMOTE
        if args.secrets_fd is not None:
            with os.fdopen(args.secrets_fd) as pipe:
                token = pipe.readline().strip()
                key = pipe.readline().strip() if remote else ""
        else:
            token = getpass.getpass("PixelHub push token: ")
            key = getpass.getpass("Provider reporting key: ") if remote else ""
        if not token or (remote and not key):
            sys.stderr.write("Missing credential. No update sent.\n")
            return 1
        now = datetime.now(UTC)
        reading = (
            provider(args.source, key, now, request)
            if remote
            else local(args.source, sys.stdin, now)
        )
        send(args.push_url, token, reading)
    except HTTPError as exc:
        sys.stderr.write(
            f"HTTP {exc.code} from {urlsplit(exc.url).hostname}. Check access and rate limits.\n"
        )
        return 1
    except (
        ValueError,
        TypeError,
        OSError,
        AttributeError,
        KeyError,
        InvalidOperation,
        OverflowError,
        EOFError,
        RecursionError,
    ):
        sys.stderr.write(
            "Collection failed. Check input, URL, credentials and network. No confirmed update.\n"
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
