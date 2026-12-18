"""Read one explicitly configured service or one repository's workflow status."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import math
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Self

import httpx
from pydantic import AwareDatetime, BaseModel

from pixelhub.providers.base import Provider, get_json
from pixelhub.providers.netguard import (
    USER_AGENT,
    GuardedTransport,
    Resolver,
    read_limited,
    resolve_safe,
    system_resolver,
)


@dataclass(frozen=True, slots=True)
class Check:
    status: str
    latency_ms: float | None = None
    code: int | None = None
    run_number: int | None = None
    updated_at: datetime | None = None
    setup: bool = False


def _token(value: str | None) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:20] if value else "unset"


_KUMA_STATUS = {0: "Down", 1: "Up", 2: "Pending", 3: "Maintenance"}
_METRIC = re.compile(r"(monitor_status|monitor_response_time)\{(.*)\}\s+(\S+)(?:\s+\d+)?")
_LABEL = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)=("(?:[^"\\]|\\.)*")(?:,\s*|$)')


def _monitor(labels: str) -> str | None:
    """Match a whole label, never a substring inside a URL or another label."""
    pos = 0
    while pos < len(labels):
        match = _LABEL.match(labels, pos)
        if not match:
            return None
        if match[1] == "monitor_name":
            return str(json.loads(match[2]))
        pos = match.end()
    return None


def kuma(text: str, monitor: str) -> Check:
    values: dict[str, float] = {}
    for line in text.splitlines():
        match = _METRIC.fullmatch(line)
        if not match or _monitor(match[2]) != monitor:
            continue
        if match[1] in values:
            return Check("--")  # duplicate friendly names are ambiguous
        number = float(match[3])
        if math.isfinite(number) and number >= 0:
            values[match[1]] = number
    status = values.get("monitor_status")
    if status is None or not status.is_integer():
        return Check("--")
    return Check(_KUMA_STATUS.get(int(status), "--"), values.get("monitor_response_time"))


class ServiceCheck(Provider[Check]):
    id = "service-check"
    source = "Service check"
    refresh_interval = timedelta(minutes=1)
    stale_after = timedelta(minutes=3)
    min_request_interval = timedelta(seconds=2)
    backoff_base = timedelta(minutes=1)

    def __init__(
        self,
        kind: str,
        target: str | None,
        *,
        allow_private: bool = False,
        monitor: str = "",
        resolver: Resolver = system_resolver,
        inner: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.kind = kind
        self._target = target
        self.allow_private = allow_private
        self.monitor = monitor
        self._resolver = resolver
        self._inner = inner

    @property
    def params(self) -> tuple[str, str, bool, str]:
        return self.kind, _token(self._target), self.allow_private, _token(self.monitor)

    async def _tcp(self, url: httpx.URL) -> Check:
        if url.scheme != "tcp" or not url.port or url.userinfo or url.path != "/" or url.query:
            raise ValueError("invalid TCP target")
        # resolve_safe accepts HTTP(S) only. Keep the explicit TCP port for
        # both validation and the sole connection, pinned to one checked IP.
        addresses = await resolve_safe(
            url.copy_with(scheme="https"), allow_private=self.allow_private, resolver=self._resolver
        )
        start = time.monotonic()
        _, writer = await asyncio.open_connection(str(addresses[0]), url.port)
        latency = (time.monotonic() - start) * 1000
        writer.close()
        await writer.wait_closed()
        return Check("Up", latency)

    async def _http(self, url: httpx.URL) -> Check:
        headers = {"User-Agent": USER_AGENT}
        if url.scheme not in ("http", "https"):
            raise ValueError("invalid HTTP target")
        if self.kind == "kuma":
            if not url.path.endswith("/metrics") or url.query or url.username:
                raise ValueError("invalid metrics target")
            if url.password:
                if url.scheme != "https":
                    raise ValueError("API keys require HTTPS")
                token = base64.b64encode(f":{url.password}".encode()).decode()
                headers["Authorization"] = f"Basic {token}"
                url = url.copy_with(userinfo=b"")
        elif url.userinfo:
            raise ValueError("credentials not supported")
        request = httpx.Request("GET", url, headers=headers)
        async with GuardedTransport(
            allow_private=self.allow_private, resolver=self._resolver, inner=self._inner
        ) as transport:
            start = time.monotonic()
            response = await transport.handle_async_request(request)
            try:
                elapsed = (time.monotonic() - start) * 1000
                if self.kind == "kuma":
                    if not response.is_success:
                        raise ValueError("metrics unavailable")
                    return kuma((await read_limited(response, 1 << 20)).decode(), self.monitor)
                return Check("Up" if response.is_success else "Down", elapsed, response.status_code)
            finally:
                await response.aclose()

    async def fetch(self, client: httpx.AsyncClient) -> Check:
        del client
        if not self._target or (self.kind == "kuma" and not self.monitor):
            return Check("--", setup=True)
        try:
            url = httpx.URL(self._target)
            if not url.host or url.fragment:
                raise ValueError("invalid target")  # noqa: TRY301
            async with asyncio.timeout(6):
                return await (self._tcp(url) if self.kind == "tcp" else self._http(url))
        except (TimeoutError, httpx.NetworkError, httpx.TimeoutException, OSError):
            if self.kind != "kuma":
                return Check("Down")
            raise ValueError("Monitor target unavailable") from None
        except Exception:  # noqa: BLE001 - provider status must not echo a private target or secret
            raise ValueError("Check the target, network policy and credentials") from None

    def simulated(self) -> Self:
        return self

    def sample(self, now: datetime) -> Check:
        return Check(
            "Up", float(18 + now.minute % 8), httpx.codes.OK if self.kind == "http" else None
        )


class _Run(BaseModel):
    status: str
    conclusion: str | None = None
    run_number: int
    updated_at: AwareDatetime


class _Runs(BaseModel):
    workflow_runs: list[_Run]


_RESULTS = {
    "success": "Passed",
    "failure": "Failed",
    "timed_out": "Timed out",
    "cancelled": "Cancelled",
    "in_progress": "Running",
    "queued": "Queued",
    "waiting": "Waiting",
    "skipped": "Skipped",
    "pending": "Pending",
    "action_required": "Action needed",
    "neutral": "Neutral",
    "requested": "Requested",
}


class GitHubActions(Provider[Check]):
    id = "github-actions"
    source = "GitHub Actions"
    refresh_interval = timedelta(minutes=5)
    stale_after = timedelta(minutes=15)
    min_request_interval = timedelta(seconds=65)
    backoff_base = timedelta(minutes=5)

    def __init__(self, repository: str, branch: str, key: str | None) -> None:
        self.repository = repository
        self.branch = branch
        self._key = key

    @property
    def params(self) -> tuple[str, str, str]:
        return _token(self.repository), _token(self.branch), _token(self._key)

    async def fetch(self, client: httpx.AsyncClient) -> Check:
        if not self.repository:
            return Check("--", setup=True)
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2026-03-10"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        params = {"per_page": "1"}
        if self.branch:
            params["branch"] = self.branch
        data = await get_json(
            client,
            f"https://api.github.com/repos/{self.repository}/actions/runs",
            _Runs,
            headers=headers,
            params=params,
        )
        if not data.workflow_runs:
            return Check("No runs")
        run = data.workflow_runs[0]
        return Check(
            _RESULTS.get(run.conclusion or run.status, "--"),
            run_number=run.run_number,
            updated_at=run.updated_at,
        )

    def simulated(self) -> Self:
        return self

    def sample(self, now: datetime) -> Check:
        return Check("Passed", run_number=48, updated_at=now - timedelta(minutes=7))
