"""Offline dashboard sharing accepts a bounded layout, never a full backup or app options."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from tests.apiclient import running

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig

ROOT = "/api/dashboards"
GALLERY = f"{ROOT}/marketplace"
REVIEW = f"{GALLERY}/review"


@pytest.fixture
def client(make_boot: Callable[..., BootConfig]) -> Iterator[TestClient]:
    with running(make_boot()) as test_client:
        yield test_client


def test_marketplace_review_is_private_and_has_no_side_effects(client: TestClient) -> None:
    before = client.get(ROOT).json()
    response = client.get(GALLERY)
    assert response.status_code == 200
    entries = response.json()
    assert len(entries) >= 3
    for entry in entries:
        reviewed = client.post(REVIEW, json=entry["preset"])
        assert reviewed.status_code == 200, reviewed.text
        body = reviewed.json()
        assert body["access"] == "private"
        assert body["public_control"] is False
        assert body["pages"][0]["widgets"]
    assert client.get(ROOT).json() == before
    for entry in entries:
        copy = client.post(
            ROOT, json={"dashboard": client.post(REVIEW, json=entry["preset"]).json()}
        )
        assert copy.status_code == 201
        assert copy.json()["link"] is None


def test_shared_preset_removes_free_text_options_identifiers_and_access(client: TestClient) -> None:
    body: dict[str, Any] = {
        "name": "Sensitive dashboard",
        "access": "public",
        "public_control": True,
        "pages": [
            {
                "id": "psecret",
                "name": "Sensitive page",
                "widgets": [
                    {
                        "id": "wsecret",
                        "type": "value",
                        "app": "@system",
                        "title": "Sensitive title",
                        "options": {"path": "api_key", "token": "Sensitive key"},
                        "landscape": {"x": 0, "y": 1, "w": 4, "h": 3},
                    },
                    {
                        "id": "w2",
                        "type": "weather.now",
                        "app": "weather",
                        "options": {"message": "Sensitive note"},
                        "landscape": {"x": 4, "y": 1, "w": 4, "h": 3},
                    },
                ],
            }
        ],
    }
    created = client.post(ROOT, json={"dashboard": body}).json()["dashboard"]
    path = f"{ROOT}/{created['id']}/preset"
    export = client.get(path)
    assert export.status_code == 200
    for hidden in ("Sensitive", "secret", "@system", "options", "token", "access", created["id"]):
        assert hidden not in export.text
    reviewed = client.post(REVIEW, json=export.json()).json()
    first, second = reviewed["pages"][0]["widgets"]
    assert first["type"] == "note"
    assert first["app"] is None
    assert second["type"] == "weather.now"
    assert second["app"] == "weather"
    assert first["landscape"] == body["pages"][0]["widgets"][0]["landscape"]
    client.cookies.clear()
    assert client.get(GALLERY).status_code == 401
    assert client.get(path).status_code == 401
    assert client.post(REVIEW, json=export.json()).status_code == 401


def test_rejects_unsafe_content_and_overlaps(client: TestClient) -> None:
    preset = client.get(GALLERY).json()[0]["preset"]
    for extra in ({"version": 9}, {"access": "public"}, {"url": "https://example.invalid"}):
        assert client.post(REVIEW, json={**preset, **extra}).status_code == 422
    tile = preset["pages"][0]["widgets"][0]
    for field in (
        {"options": {"text": "secret"}},
        {"type": "frame"},
        {"app": "tiles"},
        {"title": "x"},
    ):
        altered = {**preset, "pages": [{"rows": 8, "widgets": [{**tile, **field}]}]}
        assert client.post(REVIEW, json=altered).status_code == 422
    preset["pages"][0]["widgets"].append(tile)
    assert client.post(REVIEW, json=preset).status_code == 422
