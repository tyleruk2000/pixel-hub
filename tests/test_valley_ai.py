import asyncio
import json
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from pydantic import ValidationError

from pixelhub.apps.valley import ValleyApp, ValleyConfig, save
from pixelhub.apps.valley.gazette import CACHE, MAX_BYTES, URL, Selection
from pixelhub.apps.valley.model import World
from pixelhub.sdk import AppStorage, Location, Preferences, RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester
from tests.test_app_catalogue import SCREENS
from tests.test_data_apps import NOW
from tests.test_hires_apps import assert_paper

CONFIG = ValleyConfig(gazette_ai="qwen3:0.6b", view="gazette", weather=False)
EDITOR = "pixelhub.apps.valley.gazette.generate"
CLIENT = "pixelhub.apps.valley.gazette.httpx.AsyncClient"


async def test_gazette_is_off_by_default() -> None:
    with pytest.raises(ValidationError):
        ValleyConfig.model_validate({"gazette_ai": "private-cloud"})
    app = ValleyApp(ValleyConfig(view="gazette"))
    tester = AppTester(app, NOW)
    with patch(EDITOR) as editor:
        await tester.start()
        await tester.stop()
        editor.assert_not_called()
    assert app.state()["gazette_ai"] == "off"
    assert tester.storage.get(CACHE) is None


async def test_selection_is_private_daily_and_persistent() -> None:
    source = World.found(NOW.date(), 42)
    source.record("PrivateName arrived in SecretPlace.")
    storage = AppStorage()
    save(source, storage)
    prefs = Preferences(location=Location("PrivateTown", 51.111, -1.333))
    requests = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert str(request.url) == URL
        assert request.method == "POST"
        assert request.headers["Accept-Encoding"] == "identity"
        body = json.loads(request.content)
        assert body["model"] == "qwen3:0.6b"
        assert not body["stream"]
        for sensitive in (
            "PrivateName",
            "SecretPlace",
            "PrivateTown",
            "51.111",
            NOW.date().isoformat(),
        ):
            assert sensitive not in request.content.decode()
        selection = Selection(headline="A new neighbour", second="A village takes root")
        return httpx.Response(200, json={"done": True, "response": selection.model_dump_json()})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    app = ValleyApp(CONFIG)
    tester = AppTester(app, NOW, prefs, storage=storage)
    with patch(CLIENT, return_value=client) as factory:
        await tester.start()
        assert app.state()["gazette_ai"] == "pending"
        before = tester.render(128, 64).image
        assert app.editor.task
        await app.editor.task
        assert factory.call_args.kwargs["trust_env"] is False
        assert factory.call_args.kwargs["follow_redirects"] is False
        assert app.state()["edition"] == [
            "A new neighbour",
            "PrivateName arrived in SecretPlace.",
            "A village takes root",
            source.chronicle[0][11:],
        ]
        assert tester.render(128, 64).image.tobytes() != before.tobytes()
        for w, h, profile in SCREENS:
            frame = tester.render(w, h, profile=profile).image
            if profile == RenderProfile.EINK:
                assert_paper(frame)
        await app.update(UpdateContext(NOW, lambda: None, prefs))
        assert tester.render_requests == 1
        assert app.state()["gazette_ai"] == "edited"
        await tester.stop()
        again = ValleyApp(CONFIG)
        runner = AppTester(again, NOW, prefs, storage=storage)
        await runner.start()
        assert again.state()["gazette_ai"] == "edited"
        assert not again.editor.task
        assert len(requests) == 1
        await runner.stop()


@pytest.mark.parametrize(
    "failure", ["timeout", "redirect", "too_big", "unknown", "incomplete", "encoding", "bad_json"]
)
async def test_unavailable_or_invalid_keeps_original(failure: str) -> None:
    requests = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("local model timeout")
        if failure == "redirect":
            return httpx.Response(302, headers={"Location": "https://example.invalid/"})
        if failure == "too_big":
            return httpx.Response(200, content="x" * (MAX_BYTES + 1))
        if failure == "encoding":
            return httpx.Response(200, headers={"content-encoding": "other"})
        if failure == "bad_json":
            return httpx.Response(200, content="not a response")
        return httpx.Response(
            200,
            json={
                "done": failure != "incomplete",
                "response": json.dumps(
                    {"headline": "Invented story", "second": "A village takes root"}
                ),
            },
        )

    app = ValleyApp(CONFIG)
    tester = AppTester(app, NOW)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    with patch(CLIENT, return_value=client):
        await tester.start()
        before = tester.render(128, 64).image
        assert app.editor.task
        await app.editor.task
        assert app.state()["gazette_ai"] == "fallback"
        assert app.state()["edition"] == []
        assert before.tobytes() == tester.render(128, 64).image.tobytes()
        assert tester.storage.get(CACHE) == {"day": str(NOW.date())}
        await tester.stop()
        await tester.start()
        assert not app.editor.task
        await tester.stop()
        assert len(requests) == 1


async def test_rollover_and_cancellation() -> None:
    app = ValleyApp(CONFIG)
    tester = AppTester(app, NOW)
    editor = AsyncMock(
        return_value=Selection(headline="A village takes root", second="A village takes root")
    )
    started = asyncio.Event()

    async def slow(_model: str, _choices: list[str]) -> None:
        started.set()
        await asyncio.Event().wait()

    with patch(EDITOR, editor):
        await tester.start()
        assert app.editor.task
        await app.editor.task
        assert len(app.editor.lines) == 2
        editor.side_effect = slow
        await app.update(UpdateContext(NOW + timedelta(days=2), lambda: None))
        await asyncio.wait_for(started.wait(), 1)
        assert editor.await_count == 2
        assert app.editor.status == "pending"
        assert app.state()["edition"] == []
        task = app.editor.task
        await tester.stop()
        assert task.cancelled()
