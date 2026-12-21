from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import httpx
import pytest

from pixelhub.apps.infrastructure import InfrastructureApp, InfrastructureConfig
from pixelhub.apps.infrastructure.readings import readings
from pixelhub.integrations.custom.http import HttpJson
from pixelhub.integrations.settings import HttpSource
from pixelhub.providers.host_metrics import HostMetrics, sample
from pixelhub.sdk import Preferences, RenderProfile, UpdateContext
from pixelhub.sdk.sources import CUSTOM_HTTP, CustomSourceRef, SourceRef
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path


NOW = datetime(2026, 12, 18, 18, 40, tzinfo=UTC)
PREFS = Preferences(timezone=UTC)
VIEWS = ("system", "prometheus", "grafana", "kubernetes", "proxmox", "docker")


@pytest.mark.asyncio
async def test_real_host_summary_collects_only_aggregate_numbers() -> None:
    async with httpx.AsyncClient() as client:
        values = await HostMetrics("system").fetch(client)
    assert isinstance(values, dict)
    assert set(values) == {"cpu_percent", "memory_percent", "disk_percent", "uptime_s"}
    for key in ("cpu_percent", "memory_percent", "disk_percent"):
        v = values[key]
        assert isinstance(v, float)
        assert 0 <= v <= 100


@pytest.mark.parametrize(
    ("view", "payload", "expected"),
    [
        (
            "kubernetes",
            {"spec": {"replicas": 3}, "status": {"readyReplicas": 2}},
            [3, 2, None, None],
        ),
        ("grafana", {"database": "ok", "version": "12.0.1", "commit": "hidden"}, ["OK", "12.0.1"]),
        (
            "proxmox",
            {
                "data": {
                    "cpu": 0.25,
                    "memory": {"used": 3, "total": 4},
                    "rootfs": {"used": 1, "total": 0},
                    "uptime": 200,
                }
            },
            [25, 75, None, 200],
        ),
        (
            "prometheus",
            {
                "status": "success",
                "data": {
                    "resultType": "vector",
                    "result": [{"value": [123456, "2.75"], "metric": {"url": "hidden"}}],
                },
            },
            [2.75],
        ),
        (
            "prometheus",
            {"status": "success", "data": {"resultType": "scalar", "result": [123456, "NaN"]}},
            [None],
        ),
        (
            "prometheus",
            {
                "status": "success",
                "data": {
                    "resultType": "vector",
                    "result": [{"value": [123, "1"]}, {"value": [123, "2"]}],
                },
            },
            [None],
        ),
        (
            "docker",
            [
                {"Names": ["/web"], "State": "running", "Command": "hidden"},
                {"Names": ["/service"], "State": "paused"},
            ],
            ["Running", "Paused"],
        ),
    ],
)
def test_validated_source_shapes(view: str, payload: Any, expected: list[Any]) -> None:
    rows = readings(view, payload)
    assert [r.value for r in rows] == expected
    assert "hidden" not in str(rows)


@pytest.mark.asyncio
async def test_custom_http_subscription_is_explicit_and_private_metadata_not_exported() -> None:
    app = InfrastructureApp(InfrastructureConfig(view="docker", source="exports"))
    tester = AppTester(
        app,
        NOW,
        PREFS,
        data={
            CUSTOM_HTTP: [
                {
                    "Names": ["/web"],
                    "State": "running",
                    "Labels": {"token": "private"},
                    "Image": "private",
                    "Command": "private",
                }
            ]
        },
    )

    def resolve(ref: SourceRef) -> HttpJson:
        assert ref == CustomSourceRef(source="exports")
        return HttpJson(
            HttpSource(id="exports", name="selected", url="https://example.org/private"), {}
        )

    await app.start(replace(tester.context(), _resolve_source=resolve))
    await app.update(UpdateContext(NOW, lambda: None, PREFS))
    assert app.state()["readings"][0]["value"] == "Running"
    assert app.state()["readings"][0]["label"] == "web"
    assert "private" not in str(app.state())
    await tester.stop()
    assert tester.subscriptions[CUSTOM_HTTP].closed


@pytest.mark.asyncio
@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize(
    ("width", "height", "profile"),
    [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (792, 272, RenderProfile.EINK),
        (240, 536, RenderProfile.COLOUR),
    ],
)
async def test_golden(
    view: str, width: int, height: int, profile: RenderProfile, tmp_path: Path
) -> None:
    config = InfrastructureConfig.model_validate({"view": view})
    app = InfrastructureApp(config)
    tester = AppTester(
        app, NOW, PREFS, data={HostMetrics.id: snapshot(sample(view, NOW), NOW, simulated=True)}
    )
    await tester.start()
    assert app.state()["simulated"]
    canvas = tester.render(width, height, profile=profile)
    if profile is RenderProfile.EINK:
        assert {c for _, c in canvas.image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
    assert_golden(canvas.image, f"infrastructure_{view}_{width}x{height}_{profile.value}", tmp_path)
    await tester.stop()


@pytest.mark.asyncio
async def test_restricted_boot_time_stays_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    def restricted() -> int:
        raise PermissionError("restricted")

    monkeypatch.setattr("psutil.boot_time", restricted)
    async with httpx.AsyncClient() as client:
        result = await HostMetrics("system").fetch(client)
    assert isinstance(result, dict)
    assert result["uptime_s"] is None
    assert result["cpu_percent"] is not None


@pytest.mark.asyncio
async def test_missing_source_and_only_listed_names_are_exposed(tmp_path: Path) -> None:
    tester = AppTester(InfrastructureApp(InfrastructureConfig(view="docker")), NOW, PREFS)
    await tester.start()
    assert not tester.app.state()["configured"]
    assert_golden(tester.render(128, 64).image, "infrastructure_setup", tmp_path)
    assert (
        tester.app.next_change(tester.render_context(792, 272, profile=RenderProfile.EINK))
        is not None
    )
    items = readings("docker", [{"Names": [f"/job-{n}"], "State": "running"} for n in range(30)])
    assert len(items) == 24
    await tester.stop()
