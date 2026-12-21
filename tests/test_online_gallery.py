"""Online layouts must pass the same private review as a local file."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import httpx
import pytest

from pixelhub.dashboards import catalogue
from pixelhub.providers.netguard import guarded_client as real_client
from tests.apiclient import running

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.config import BootConfig

ROOT = "/api/dashboards/marketplace/catalogue"
URL = "https://gallery.example.org/collection.json"
EXAMPLE = (Path(__file__).resolve().parents[1] / "community" / "layouts.json").read_bytes()


def test_opt_in_and_private_copy(
    make_boot: Callable[..., BootConfig], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    def respond(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return httpx.Response(200, content=EXAMPLE, headers={"Content-Type": "text/plain"})

    async def public(_host: str, _port: int) -> list[str]:
        return ["1.1.1.1"]

    monkeypatch.setattr(
        catalogue,
        "guarded_client",
        lambda **opts: real_client(inner=httpx.MockTransport(respond), resolver=public, **opts),
    )
    boot = make_boot()
    with running(boot) as client:
        assert client.get(ROOT).json() == {"url": None}
        assert calls == []
        before = client.get("/api/dashboards").json()
        response = client.post(ROOT, json={"url": URL, "remember": True})
        assert response.status_code == 200, response.text
        assert len(calls) == 1
        assert "authorization" not in calls[0].headers
        assert "cookie" not in calls[0].headers
        assert len(response.json()) == 4
        for e in response.json():
            body = client.post("/api/dashboards/marketplace/review", json=e["preset"]).json()
            assert body["access"] == "private"
            assert not body["public_control"]
        assert client.get("/api/dashboards").json() == before
    with running(boot) as client:
        assert client.get(ROOT).json() == {"url": URL}
        assert len(calls) == 1
        assert client.request("DELETE", ROOT, json={}).is_success
        assert client.get(ROOT).json() == {"url": None}


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "https://user:abc@example.com",
        "https://example.com/path?key=val",
        "https://example.com/#frag",
        "https://127.0.0.1/",
        "file:///a",
        "https://[::1]/",
    ],
)
def test_refuse_bad_links(make_boot: Callable[..., BootConfig], url: str) -> None:
    with running(make_boot()) as client:
        response = client.post(ROOT, json={"url": url, "remember": True})
        assert response.status_code == 422
        assert client.get(ROOT).json() == {"url": None}


@pytest.mark.parametrize(
    "content",
    [
        b"{}",
        EXAMPLE.replace(b'"pixelhub-layout"', b'"unknown"'),
        EXAMPLE.replace(b'"rows": 8', b'"rows": 8,"script": "secret"'),
        b" " * 524289,
        EXAMPLE.replace(b'"Pit wall"', b'"Morning platform"'),
    ],
)
async def test_invalid_documents_never_return_partial_results(content: bytes) -> None:
    async def public(_host: str, _port: int) -> list[str]:
        return ["1.1.1.1"]

    async with real_client(
        inner=httpx.MockTransport(
            lambda _: httpx.Response(
                200, content=content, headers={"content-type": "application/json"}
            )
        ),
        resolver=public,
    ) as client:
        with pytest.raises(catalogue.CatalogueError):
            await catalogue.fetch(client, URL)
