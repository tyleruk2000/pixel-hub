"""The sim telemetry ingest: protocol and schema, tokens and their scope, limits,
malformed input, the WebSocket and HTTP paths, and the push provider's freshness."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from starlette.websockets import WebSocketDisconnect

from pixelhub.clock import FixedClock
from pixelhub.integrations.simbridge.feed import SimBridgeFeed
from pixelhub.integrations.simbridge.protocol import (
    IRacingTelemetry,
    MessageError,
    json_schema,
    parse_message,
    parse_text,
)
from pixelhub.integrations.simbridge.recordings import RecordedSim, load_recording
from pixelhub.integrations.simbridge.service import SimBridgeService, bearer
from pixelhub.providers import ProviderManager, ProviderState
from tests.apiclient import hub_of, running
from tests.fakes import FakeClock, settle

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastapi.testclient import TestClient

    from pixelhub.config import BootConfig

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
SCHEMA = (
    Path(__file__).resolve().parent.parent
    / "protocol"
    / "sim-bridge"
    / "v1"
    / "messages.schema.json"
)


def telemetry(seq: int = 1, **data: Any) -> dict[str, Any]:
    return {
        "v": 1,
        "sim": "iracing",
        "kind": "telemetry",
        "seq": seq,
        "t": 1.0,
        "data": {"speed_mps": 50.0, "gear": 4, "rpm": 7000.0, **data},
    }


def status(connected: bool = True) -> dict[str, Any]:
    return {
        "v": 1,
        "sim": "iracing",
        "kind": "status",
        "seq": 0,
        "t": 0.0,
        "data": {"connected": connected, "bridge_version": "0.1.0"},
    }


# -- protocol ------------------------------------------------------------------------------


def test_the_committed_schema_is_generated_from_the_models() -> None:
    committed = SCHEMA.read_text(encoding="utf-8")
    generated = json.dumps(json_schema(), indent=2, sort_keys=True) + "\n"
    assert committed == generated, "run: uv run python scripts/gen_sim_bridge_schema.py"


def test_messages_are_validated_per_sim_and_kind() -> None:
    message = parse_message(telemetry(lap_last_s=81.2, future_field="ignored"))
    assert isinstance(message.data, IRacingTelemetry)
    assert message.data.lap_last_s == 81.2
    for bad, why in (
        ({**telemetry(), "v": 2}, "v"),
        ({**telemetry(), "sim": "gt7"}, "sim"),
        ({**telemetry(), "extra": 1}, "extra"),
        (telemetry(rpm=-1), "data.rpm"),
        ({**telemetry(), "kind": "standings", "sim": "msfs"}, "no standings"),
    ):
        with pytest.raises(MessageError, match=why):
            parse_message(bad)
    with pytest.raises(MessageError, match="JSON"):
        parse_text("{nope")
    with pytest.raises(MessageError, match="larger"):
        parse_text("x" * 70_000)
    with pytest.raises(MessageError, match="object"):
        parse_text("[1]")


def test_the_bundled_recordings_are_valid_and_play_in_a_loop() -> None:
    race = RecordedSim.bundled("iracing")
    assert len(load_recording("iracing_race")) > 1000
    state = race.at_offset(race.offset_of("pit_entry") + 20, NOW)
    tel = state.telemetry.value  # type: ignore[union-attr]
    assert tel.in_pit_stall
    assert tel.tyres is not None
    assert state.events[-1].event.type == "pit_entry"
    assert race.sample(NOW + timedelta(seconds=race.duration)).sim == "iracing"
    closed = race.at_offset(race.duration - 2, NOW)
    assert not closed.sim_running
    assert closed.telemetry is None


# -- the service ---------------------------------------------------------------------------


async def test_tokens_rate_limits_and_listeners() -> None:
    clock = FixedClock(NOW)
    service = SimBridgeService(None, clock.now)
    token, secret = await service.create_token("Gaming PC")
    assert secret.startswith("phsb1_")
    assert token.token_hash not in secret
    assert bearer(f"Bearer {secret}") == secret
    assert bearer(secret) is None
    assert service.authenticate(f"Bearer {secret}", "pc") == token.id
    seen: list[Any] = []
    remove = service.listen("iracing", seen.append)
    outcomes = [
        service.ingest_text(token.id, json.dumps(telemetry(i)), transport="websocket")
        for i in range(40)
    ]
    assert outcomes.count("accepted") == 30
    assert outcomes.count("dropped") == 10
    assert service.ingest_text(token.id, "{", transport="websocket") == "invalid"
    assert len(seen) == 30
    remove()
    link = service.links[token.id]
    assert (link.accepted, link.dropped, link.invalid) == (30, 10, 1)
    row = service.status()[0]
    assert row["last_message_age_s"] == 0.0
    assert row["name"] == "Gaming PC"
    await service.revoke(token.id)
    with pytest.raises(Exception, match="unknown bridge token"):
        service.authenticate(f"Bearer {secret}", "pc")


async def test_failed_authentication_is_rate_limited() -> None:
    service = SimBridgeService(None, FixedClock(NOW).now)
    for _ in range(5):
        with pytest.raises(Exception, match="unknown"):
            service.authenticate("Bearer phsb1_" + "x" * 30, "lan-host")
    with pytest.raises(Exception, match="too many"):
        service.authenticate("Bearer phsb1_" + "x" * 30, "lan-host")


async def test_the_feed_goes_stale_when_the_sim_stops() -> None:
    clock = FakeClock(NOW)
    service = SimBridgeService(None, clock.now)
    token, _ = await service.create_token("pc")
    manager = ProviderManager(clock=clock)
    manager.start()
    try:
        sub = manager.subscribe(SimBridgeFeed("iracing", service))
        await settle()
        service.ingest_text(token.id, json.dumps(status()), transport="http")
        service.ingest_text(token.id, json.dumps(telemetry()), transport="http")
        snap = sub.snapshot
        assert snap is not None
        assert snap.value.sim_running
        assert sub.status().state is ProviderState.OK
        await clock.advance(6)
        assert sub.snapshot is not None
        assert sub.snapshot.is_stale(clock.now())
        assert sub.status().state is ProviderState.STALE
        service.ingest_text(token.id, json.dumps(status(connected=False)), transport="http")
        assert sub.snapshot is not None
        assert not sub.snapshot.value.sim_running
        assert sub.snapshot.value.telemetry is None  # nothing old drawn as current
        sub.close()
    finally:
        await manager.aclose()


# -- the API ---------------------------------------------------------------------------------


def _token(client: TestClient) -> tuple[str, str]:
    created = client.post("/api/sim-bridge/tokens", json={"name": "Gaming PC"})
    assert created.status_code == 201, created.text
    body = created.json()
    return body["bridge"]["id"], body["token"]


def test_management_needs_a_session(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot(), logged_in=False) as client:
        assert client.get("/api/sim-bridge").status_code == 401
        assert client.post("/api/sim-bridge/tokens", json={"name": "x"}).status_code == 401
        assert client.get("/api/bridge/v1/info").json()["protocol"] == 1


def test_http_ingest_scope_and_status(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        token_id, secret = _token(client)
        headers = {"Authorization": f"Bearer {secret}"}
        body = {"messages": [status(), telemetry(2), {"v": 1, "nope": True}]}
        answer = client.post("/api/bridge/v1/messages", json=body, headers=headers)
        assert answer.status_code == 200
        assert answer.json()["accepted"] == 2
        assert answer.json()["invalid"] == 1
        assert client.post("/api/bridge/v1/messages", json=body).status_code == 401
        bad = {"Authorization": "Bearer phsb1_" + "z" * 32}
        assert client.post("/api/bridge/v1/messages", json=body, headers=bad).status_code == 401
        assert (
            client.post(
                "/api/bridge/v1/messages",
                content=b"x",
                headers={**headers, "content-type": "text/plain"},
            ).status_code
            == 415
        )
        assert (
            client.post(
                "/api/bridge/v1/messages", json={"messages": []}, headers=headers
            ).status_code
            == 422
        )
        # the token reaches nothing else: management ignores it (no cookie on this client)
        client.cookies.clear()
        assert client.get("/api/sim-bridge", headers=headers).status_code == 401
        assert client.get("/api/settings/general", headers=headers).status_code == 401
        hub = hub_of(client)
        bridge = hub.sim_bridge.status()[0]
        assert bridge["id"] == token_id
        assert bridge["transport"] == "http"
        assert bridge["sims"] == [
            {
                "sim": "iracing",
                "running": True,
                "version": None,
                "last_message_at": bridge["last_message_at"],
            }
        ]


def test_websocket_stream_and_revocation(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        token_id, secret = _token(client)
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect("/api/bridge/v1/stream") as ws,
        ):
            ws.receive_text()
        headers = {"Authorization": f"Bearer {secret}"}
        with client.websocket_connect("/api/bridge/v1/stream", headers=headers) as ws:
            welcome = json.loads(ws.receive_text())
            assert welcome["type"] == "welcome"
            assert welcome["max_message_bytes"] == 65536
            ws.send_text(json.dumps(status()))
            ws.send_text(json.dumps(telemetry(3, gear=5)))
            hub = hub_of(client)
            for _ in range(200):
                state = hub.sim_bridge.state("iracing")
                if state is not None and state.telemetry is not None:
                    break
                asyncio.run(asyncio.sleep(0.005))
            assert state is not None
            assert state.telemetry is not None
            assert state.telemetry.value.gear == 5
            listed = client.get("/api/sim-bridge").json()["bridges"][0]
            assert listed["connected"] is True
            assert listed["transport"] == "websocket"
            assert (
                client.request("DELETE", f"/api/sim-bridge/tokens/{token_id}", json={}).status_code
                == 204
            )
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_text()
            assert closed.value.code == 4001
        assert client.get("/api/sim-bridge").json()["bridges"] == []


def test_invalid_streams_are_closed(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        _, secret = _token(client)
        headers = {"Authorization": f"Bearer {secret}"}
        with client.websocket_connect("/api/bridge/v1/stream", headers=headers) as ws:
            ws.receive_text()
            for _ in range(20):
                ws.send_text("not json")
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_text()
            assert closed.value.code == 4000


def test_tokens_survive_a_restart(make_boot: Callable[..., BootConfig], tmp_path: Path) -> None:
    boot = make_boot()
    with running(boot) as client:
        _, secret = _token(client)
    with running(boot, logged_in=False) as client:
        assert hub_of(client).sim_bridge.authenticate(f"Bearer {secret}", "x").startswith("b")
    del tmp_path
