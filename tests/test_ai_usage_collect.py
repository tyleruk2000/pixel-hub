"""Public response contracts. No accounts or external requests required."""

from __future__ import annotations

import json
import runpy
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from pixelhub.apps.ai_usage.model import Usage

NOW = datetime(2026, 12, 18, 12, tzinfo=UTC)
TOOL = Path(__file__).parents[1] / "tools" / "ai-usage" / "collect.py"
collector = runpy.run_path(str(TOOL))
provider = collector["provider"]
local = collector["local"]


@pytest.mark.parametrize(
    ("source", "reply", "expected"),
    [
        (
            "openai",
            {
                "data": [{"results": [{"amount": {"currency": "usd", "value": 3.14}}]}],
                "has_more": False,
            },
            3.14,
        ),
        (
            "anthropic",
            {"data": [{"cost": {"currency": "USD", "amount": "312.5"}}], "has_more": False},
            3.125,
        ),
        ("openrouter", {"data": {"total_credits": 45, "total_usage": 10}}, 10),
    ],
)
def test_usage_contracts(source: str, reply: dict[str, Any], expected: float) -> None:
    def request(url: str, headers: dict[str, str]) -> dict[str, Any]:
        assert url.startswith("https://")
        assert "example-key" not in url
        if source == "anthropic":
            assert headers["x-api-key"] == "example-key"
            assert headers["anthropic-beta"] == "analytics-usage-cost-2026-08-24"
            assert "/organizations/analytics/cost?" in url
        else:
            assert headers["Authorization"] == "Bearer example-key"
        return reply

    output = provider(source, "example-key", NOW, request)
    reading = Usage.model_validate(output)
    assert reading.used == expected
    if source == "openrouter":
        assert reading.limit == 45
        assert reading.window is None
    else:
        assert reading.limit is None
        assert reading.window is not None
        assert reading.window.monthly()


def test_pages_are_summed_and_malformed_replies_do_not_turn_into_zero() -> None:
    def request(url: str, headers: dict[str, str]) -> dict[str, Any]:
        assert headers["Authorization"].startswith("Bearer ")
        page = parse_qs(urlsplit(url).query).get("page")
        return {
            "data": [{"results": [{"amount": {"currency": "usd", "value": 3}}]}],
            "has_more": page is None,
            "next_page": "a+b",
        }

    assert provider("openai", "example-key", NOW, request)["used"] == 6
    for response in (
        {"data": [], "has_more": False},
        {"data": [{"results": []}], "has_more": True},
    ):
        with pytest.raises(ValueError, match=r"Incomplete report|No cost data"):
            provider("openai", "example-key", NOW, lambda *_args, reply=response: reply)


def test_only_aggregates_from_user_supplied_streams_leave_local_machine() -> None:
    events = [
        {"type": "thread.started", "thread_id": "private"},
        {"type": "item.completed", "item": {"text": "private"}},
        {
            "type": "turn.completed",
            "usage": {
                "input_tokens": 55,
                "cached_input_tokens": 30,
                "output_tokens": 21,
                "reasoning_output_tokens": 7,
            },
        },
    ]
    output = local("codex", StringIO("\n".join(map(json.dumps, events))), NOW)
    usage = Usage.model_validate(output)
    assert usage.used == 76
    assert usage.sessions == 1
    assert usage.limit is None
    assert not usage.cumulative
    assert "private" not in json.dumps(output)
    status = {
        "rate_limits": {
            "five_hour": {"used_percentage": 23.5, "resets_at": NOW.timestamp() + 3600}
        },
        "cwd": "private",
    }
    report = local("claude-5h", StringIO(json.dumps(status)), NOW)
    assert Usage.model_validate(report).percent == 23.5
    assert "private" not in json.dumps(report)
    with pytest.raises(ValueError, match="Requested rate limit"):
        local("claude-7d", StringIO(json.dumps(status)), NOW)
    with pytest.raises(ValueError, match="No completed turns"):
        local("codex", StringIO(""), NOW)


@pytest.mark.parametrize(
    "url",
    [
        "https://user:pw@example.com/api/push/k",
        "http://example.com/api/push/k",
        "https://example.com/api/hooks/k",
        "https://example.com/api/push/k?token=untrusted",
        "file:///api/push/k",
    ],
)
def test_disallow_unsafe_or_unscoped_destinations(url: str) -> None:
    with pytest.raises(ValueError, match="scoped PixelHub"):
        collector["check_destination"](url)


def test_push_transport_sends_only_usage_and_scoped_header(monkeypatch: pytest.MonkeyPatch) -> None:
    def receive(url: str, headers: dict[str, str], body: bytes) -> dict[str, str]:
        assert url == "http://127.0.0.1:8080/api/push/usage"
        assert headers == {"Content-Type": "application/json", "X-PixelHub-Token": "fake-scope"}
        assert json.loads(body) == {"data": {"used": 3}, "ttl": 3600}
        return {"status": "accepted"}

    monkeypatch.setitem(collector["send"].__globals__, "request", receive)
    collector["send"]("http://127.0.0.1:8080/api/push/usage", "fake-scope", {"used": 3})
    assert collector["NoRedirect"]().redirect_request() is None
