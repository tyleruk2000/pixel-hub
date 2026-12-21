from __future__ import annotations

import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from pydantic import ValidationError

from pixelhub.apps.uptime import UptimeApp, UptimeConfig
from pixelhub.providers.uptime import Check, GitHubActions, ServiceCheck, kuma
from pixelhub.sdk import AppEvent, Preferences, RenderProfile, UpdateContext
from pixelhub.sdk.screen import GOOD
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 12, 18, 18, 40, tzinfo=UTC)
PREFS = Preferences(timezone=UTC)
LINK = "https://service.example.org/health?token=not-public"


async def resolve(_name: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "status"), [(200, "Up"), (204, "Up"), (302, "Down"), (503, "Down")]
)
async def test_http_check_no_redirects_and_no_url_logging(
    code: int, status: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    seen: list[httpx.Request] = []

    def serve(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(code, headers={"Location": "http://127.0.0.1"})

    source = ServiceCheck("http", LINK, resolver=resolve, inner=httpx.MockTransport(serve))
    async with httpx.AsyncClient() as client:
        value = await source.fetch(client)
    assert value.status == status
    assert value.code == code
    assert len(seen) == 1
    assert seen[0].url.host == "93.184.216.34"
    assert seen[0].headers["Host"] == "service.example.org"
    assert "not-public" not in caplog.text + str(source.key) + str(value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "target", "private"),
    [
        ("tcp", "tcp://127.0.0.1:8020", False),
        ("tcp", "tcp://127.0.0.1:1-10", True),
        ("tcp", "tcp://service.example.org:8080/path", True),
        ("http", "http://169.254.169.254/", True),
        ("http", "file:///etc/hosts", True),
        ("kuma", "http://:not-public@service.example.org/metrics", True),
        ("http", "https://:not-public@service.example.org/", False),
    ],
)
async def test_block_policy_does_not_report_an_outage(
    kind: str, target: str, private: bool
) -> None:
    def forbidden(_request: httpx.Request) -> httpx.Response:
        pytest.fail("blocked target must not be contacted")

    provider = ServiceCheck(
        kind,
        target,
        monitor="A",
        allow_private=private,
        resolver=resolve,
        inner=httpx.MockTransport(forbidden),
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(ValueError, match="target") as err:
            await provider.fetch(client)
    assert "not-public" not in str(err.value)


@pytest.mark.asyncio
async def test_tcp_pins_one_address_sends_no_data_and_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    writer = Mock(wait_closed=AsyncMock())
    connect = AsyncMock(return_value=(None, writer))
    monkeypatch.setattr("asyncio.open_connection", connect)
    provider = ServiceCheck("tcp", "tcp://service.example.org:8123", resolver=resolve)
    async with httpx.AsyncClient() as client:
        assert (await provider.fetch(client)).status == "Up"
        connect.assert_awaited_once_with("93.184.216.34", 8123)
        writer.close.assert_called_once()
        writer.wait_closed.assert_awaited_once()
        writer.write.assert_not_called()
        connect.side_effect = ConnectionRefusedError()
        assert (await provider.fetch(client)).status == "Down"


def test_kuma_reads_exact_monitor_avoids_duplicate_or_missing_labels() -> None:
    lines = (
        'monitor_status{monitor_name="NAS copy"} 0\n'
        'monitor_status{monitor_name="NAS",monitor_url="hidden"} 1\n'
        'monitor_response_time{monitor_name="NAS"} 24.5\n'
    )
    result = kuma(lines, "NAS")
    assert result.status == "Up"
    assert result.latency_ms == 24.5
    assert "hidden" not in str(result)
    assert kuma(lines, "Other").status == "--"
    assert kuma(lines + lines, "NAS").status == "--"
    assert kuma('monitor_status{monitor_name="NAS"} 3', "NAS").status == "Maintenance"


@pytest.mark.asyncio
async def test_kuma_key_stays_bound_to_https_host() -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Basic OnNhbXBsZQ=="
        assert not request.url.userinfo
        return httpx.Response(200, text='monitor_status{monitor_name="A"} 0')

    provider = ServiceCheck(
        "kuma",
        "https://:sample@service.example.org/metrics",
        monitor="A",
        resolver=resolve,
        inner=httpx.MockTransport(serve),
    )
    async with httpx.AsyncClient() as client:
        assert (await provider.fetch(client)).status == "Down"


@pytest.mark.asyncio
async def test_actions_result_and_no_leaked_metadata() -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.github.com"
        assert request.url.path == "/repos/org/project/actions/runs"
        assert request.url.params["branch"] == "main"
        assert request.headers["authorization"] == "Bearer not-public"
        return httpx.Response(
            200,
            json={
                "workflow_runs": [
                    {
                        "status": "completed",
                        "conclusion": "failure",
                        "run_number": 34,
                        "updated_at": "2026-12-18T16:00:00Z",
                        "head_commit": {"message": "hidden"},
                    }
                ]
            },
        )

    provider = GitHubActions("org/project", "main", "not-public")
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        result = await provider.fetch(client)
    assert result.status == "Failed"
    assert result.run_number == 34
    assert "not-public" not in str(provider.key)
    assert "hidden" not in repr(result)
    with pytest.raises(ValidationError):
        UptimeConfig(repository="org/project/../other")


@pytest.mark.asyncio
async def test_only_fresh_transitions_emit_events() -> None:
    app = UptimeApp(UptimeConfig(notify=True))
    tester = AppTester(app, NOW, PREFS, secrets={"uptime_endpoint": LINK})
    events: list[AppEvent] = []
    await app.start(replace(tester.context(), _emit_event=events.append, app_id="uptime"))
    ctx = UpdateContext(NOW, lambda: None, PREFS)
    sub = tester.subscriptions[ServiceCheck.id]
    for status in ("Up", "Down", "Down", "Up"):
        sub.set(Check(status))
        await app.update(ctx)
    assert [e.kind for e in events] == ["uptime.down", "uptime.up"]
    sub.set(snapshot(Check("Down"), NOW, simulated=True))
    await app.update(ctx)
    sub.set(snapshot(Check("Up"), NOW - timedelta(hours=2)))
    await app.update(ctx)
    assert len(events) == 2
    assert "not-public" not in str(events) + str(app.state())
    await tester.stop()
    assert sub.closed


@pytest.mark.asyncio
@pytest.mark.parametrize("view", ["http", "tcp", "kuma", "actions"])
@pytest.mark.parametrize(
    ("width", "height", "profile"),
    [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (792, 272, RenderProfile.EINK),
        (240, 536, RenderProfile.COLOUR),
        (800, 480, RenderProfile.COLOUR),
    ],
)
async def test_goldens(
    view: str, width: int, height: int, profile: RenderProfile, tmp_path: Path
) -> None:
    config: dict[str, Any] = {"view": view, "name": "Workshop"}
    tester = AppTester(UptimeApp(UptimeConfig.model_validate(config)), NOW, PREFS)
    await tester.start()
    (sub,) = tester.subscriptions.values()
    sub.set(snapshot(sub.provider.simulated().sample(NOW), NOW, simulated=True))
    assert tester.app.state()["simulated"]
    canvas = tester.render(width, height, profile=profile)
    if profile is RenderProfile.EINK:
        assert {c for _, c in canvas.image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
    assert_golden(canvas.image, f"uptime_{view}_{width}x{height}_{profile.value}", tmp_path)
    await tester.stop()


@pytest.mark.asyncio
async def test_ambiguous_dns_is_unknown_and_endpoint_setup(tmp_path: Path) -> None:
    async def mixed(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34", "127.0.0.1"]

    provider = ServiceCheck("http", LINK, resolver=mixed)
    async with httpx.AsyncClient() as client:
        with pytest.raises(ValueError, match="target"):
            await provider.fetch(client)
    tester = AppTester(UptimeApp(UptimeConfig()), NOW, PREFS)
    await tester.start()
    sub = tester.subscriptions[ServiceCheck.id]
    for name, value in (
        ("waiting", None),
        ("setup", Check("--", setup=True)),
        ("down", Check("Down", code=503)),
        ("error", ValueError("Check target")),
    ):
        sub.set(value)
        assert_golden(tester.render(128, 64).image, f"uptime_{name}", tmp_path)
    assert tester.app.next_change(tester.render_context(64, 32)) == NOW + timedelta(minutes=1)
    await tester.stop()


@pytest.mark.parametrize(
    ("state", "check"),
    [
        ("down", Check("Down", code=503, latency_ms=46.1)),
        ("unknown", Check("--")),
        ("maintenance", Check("Maintenance")),
        ("stale", Check("Up", code=200)),
    ],
)
async def test_status_art(tmp_path: Path, state: str, check: Check) -> None:
    updated = NOW - timedelta(hours=2) if state == "stale" else NOW
    tester = AppTester(
        UptimeApp(
            UptimeConfig(
                name="Workshop",
                view="kuma" if state in ("maintenance", "unknown") else "http",
                monitor="Workshop",
            )
        ),
        NOW,
        PREFS,
        {ServiceCheck.id: snapshot(check, updated)},
    )
    await tester.start()
    for width, height, profile in [
        (800, 480, RenderProfile.COLOUR),
        (792, 272, RenderProfile.EINK),
        (128, 64, RenderProfile.MATRIX),
    ]:
        image = tester.render(width, height, profile=profile).image
        if profile == RenderProfile.EINK:
            assert {c for _, c in image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
        else:
            assert GOOD not in [
                color for _, color in image.getcolors(maxcolors=width * height) or []
            ]
        assert_golden(image, f"uptime_status_{state}_{width}x{height}", tmp_path)
    await tester.stop()
