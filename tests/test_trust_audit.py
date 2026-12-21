"""Exercise the backup boundary with every scoped credential active together."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from tests.apiclient import running
from tests.devicekit import pair

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pixelhub.config import BootConfig


def test_backup_carries_configuration_without_credentials(
    make_boot: Callable[..., BootConfig], tmp_path: Path
) -> None:
    with running(make_boot()) as client:
        secret = "synthetic-api-credential"
        saved = client.put("/api/settings/secrets/test.token", json={"value": secret})
        assert saved.status_code == 204
        device, target_id = pair(client, "eink-792x272")
        assert device.pairing is not None
        bridge = client.post("/api/sim-bridge/tokens", json={"name": "Gaming PC"})
        page = {"name": "Kitchen", "pages": [{"id": "page", "name": "Today"}]}
        dashboard = client.post("/api/dashboards", json={"dashboard": page})
        dashboard_id = dashboard.json()["dashboard"]["id"]
        link = client.post(f"/api/dashboards/{dashboard_id}/link", json={})
        sources = [
            {"kind": "webhook", "id": "door", "name": "Door"},
            {"kind": "push", "id": "meter", "name": "Meter"},
        ]
        result = client.put("/api/integrations/sources", json={"sources": sources})
        tokens = result.json()["new_tokens"]
        credentials = (
            secret,
            client.cookies["pixelhub_session"],
            device.pairing.token,
            bridge.json()["token"],
            link.json()["token"],
            tokens["door"],
            tokens["meter"],
        )
        response = client.get("/api/settings/backup")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        for value in credentials:
            assert value not in response.text
            assert hashlib.sha256(value.encode()).hexdigest() not in response.text
        backup = response.json()
        assert [d["id"] for d in backup["dashboards"]] == [dashboard_id]
        assert [t["id"] for t in backup["targets"]] == [target_id]
        assert {s["id"]: s["token_hash"] for s in backup["custom_sources"]["sources"]} == {
            "door": "",
            "meter": "",
        }

    with running(make_boot(data_dir=tmp_path / "fresh")) as fresh:
        assert fresh.post("/api/settings/restore", json=backup).status_code == 200
        assert fresh.get("/api/settings/secrets").json() == []
        assert fresh.get("/api/sim-bridge").json()["bridges"] == []
