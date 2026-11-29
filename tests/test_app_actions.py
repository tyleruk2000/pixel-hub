"""App actions: manifest validation, engine routing (starting the app when nothing shows
it), the input fallback, and the actions API with its errors and rate limit."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from pydantic import ValidationError

from pixelhub.engine import ActionUnavailableError, Engine, UnknownActionError
from pixelhub.registry import AppRegistry, InstalledApp, PluginError, validate_plugin_class
from pixelhub.sdk import ActionError, AppAction, AppContext, AppPlugin, InputEvent, NoConfig
from tests.apiclient import hub_of, running
from tests.fakes import FakeClock, RecordingSink, manifest, settle

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.config import BootConfig
    from pixelhub.sdk import Canvas, RenderContext


class Counter(AppPlugin[NoConfig]):
    manifest = manifest(
        "counter",
        actions=(
            AppAction(id="add", label="Add", input="select"),
            AppAction(id="clear", label="Clear", when="has_count"),
            AppAction(id="refuse", label="Refuse"),
        ),
    )
    starts = 0
    stops = 0

    def __init__(self, config: NoConfig) -> None:
        super().__init__(config)
        self.count = 0
        self.sources: list[str] = []

    async def start(self, ctx: AppContext) -> None:
        type(self).starts += 1
        self.count = int(ctx.storage.get("count", 0))  # type: ignore[arg-type]

    async def stop(self) -> None:
        type(self).stops += 1

    async def on_action(self, action_id: str, ctx: AppContext) -> None:
        self.sources.append(ctx.source)
        if action_id == "refuse":
            raise ActionError("not today")
        self.count = self.count + 1 if action_id == "add" else 0
        ctx.storage.set("count", self.count)

    def state(self) -> dict[str, Any]:
        return {"count": self.count, "has_count": self.count > 0}

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        canvas.pixel(0, 0, (50 * self.count, 0, 0))


@pytest.fixture(autouse=True)
def _reset() -> None:
    Counter.starts = Counter.stops = 0


def make_engine(plugin: AppPlugin[Any], clock: FakeClock | None = None) -> Engine:
    registry = AppRegistry({plugin.manifest.id: InstalledApp(plugin, "builtin")})
    return Engine(registry, clock=clock or FakeClock())


def test_manifest_rejects_duplicate_and_malformed_actions() -> None:
    with pytest.raises(ValidationError, match="must not repeat"):
        manifest("x", actions=(AppAction(id="a", label="A"), AppAction(id="a", label="B")))
    with pytest.raises(ValidationError):
        AppAction(id="Bad Id", label="A")


def test_apps_with_actions_must_implement_on_action() -> None:
    class Lazy(AppPlugin[NoConfig]):
        manifest = manifest("lazy", actions=(AppAction(id="go", label="Go"),))

        def render(self, canvas: Canvas, ctx: RenderContext) -> None:
            del canvas, ctx

    with pytest.raises(PluginError, match="on_action"):
        validate_plugin_class(Lazy)
    assert validate_plugin_class(Counter) is Counter


async def test_an_action_starts_a_stopped_app_for_its_duration() -> None:
    plugin = Counter(NoConfig())
    engine = make_engine(plugin)
    await engine.run_action("counter", "add")
    assert (plugin.count, Counter.starts, Counter.stops) == (1, 1, 1)
    assert plugin.sources == ["api"]
    assert engine.storage("counter").get("count") == 1
    await engine.shutdown()


async def test_a_running_app_keeps_running_and_renders_again() -> None:
    plugin = Counter(NoConfig())
    clock = FakeClock()
    engine = make_engine(plugin, clock)
    sink = RecordingSink()
    attachment = engine.attach("counter", 16, 16, sink)
    await settle()
    await engine.run_action("counter", "add", source="mqtt")
    await clock.advance(0.1)  # past the minimum render spacing
    assert (Counter.starts, Counter.stops) == (1, 0)
    assert sink.frames[-1].data[0] == 50  # the new count, drawn at once
    assert plugin.sources == ["mqtt"]
    await engine.detach(attachment)
    await engine.shutdown()


async def test_unknown_unavailable_and_refused_actions() -> None:
    engine = make_engine(Counter(NoConfig()))
    with pytest.raises(UnknownActionError):
        await engine.run_action("counter", "nope")
    with pytest.raises(ActionUnavailableError):
        await engine.run_action("counter", "clear")  # nothing to clear yet
    with pytest.raises(ActionError, match="not today"):
        await engine.run_action("counter", "refuse")
    assert [(a.id, ok) for a, ok in engine.actions("counter")] == [
        ("add", True),
        ("clear", False),
        ("refuse", True),
    ]
    await engine.shutdown()


async def test_unhandled_input_runs_the_bound_action() -> None:
    plugin = Counter(NoConfig())
    engine = make_engine(plugin)
    attachment = engine.attach("counter", 16, 16, RecordingSink())
    await settle()
    assert engine.deliver_input("counter", InputEvent("select", target="t1")) is True
    assert engine.deliver_input("counter", InputEvent("back")) is False
    await settle()
    assert plugin.count == 1
    assert plugin.sources == ["input"]
    await engine.detach(attachment)
    await engine.shutdown()


def test_actions_api(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        timers = client.get("/api/apps/timers").json()
        offered = {a["id"]: a["available"] for a in timers["actions"]}
        assert offered == {"start": True, "pause": False, "reset": False, "next": False}

        response = client.post("/api/apps/timers/actions/start", json={})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["state"]["status"] == "running"
        assert {a["id"] for a in body["actions"] if a["available"]} == {"pause", "reset"}

        assert client.post("/api/apps/timers/actions/start", json={}).status_code == 409
        assert client.post("/api/apps/timers/actions/nope", json={}).status_code == 404
        assert client.post("/api/apps/timers/actions/Bad!", json={}).status_code == 422
        assert client.post("/api/apps/nope/actions/start", json={}).status_code == 404
        assert client.post("/api/apps/timers/actions/pause").status_code == 415  # CSRF guard
        events = [e["message"] for e in client.get("/api/events").json()]
        assert "Timers: Start (api)" in events

        statuses = [
            client.post("/api/apps/timers/actions/reset", json={}).status_code for _ in range(12)
        ]
        assert 429 in statuses
        limited = client.post("/api/apps/timers/actions/reset", json={})
        assert limited.status_code == 429
        assert int(limited.headers["Retry-After"]) >= 1

        client.put("/api/apps/clock/enabled", json={"enabled": False})
        assert client.post("/api/apps/clock/actions/x", json={}).status_code == 409


def test_actions_need_a_session(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot(), logged_in=False) as client:
        assert client.post("/api/apps/timers/actions/start", json={}).status_code == 401
        assert hub_of(client).engine.storage("timers").get("timer") is None
