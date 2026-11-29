"""End to end: the bridge (``bridge/``) in replay mode, its real adapters and WebSocket
transport, against a real PixelHub served by uvicorn; the iRacing app on the main
display then shows the replayed race."""

from __future__ import annotations

import asyncio
import json
import socket
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
import uvicorn
from PIL import Image
from websockets.asyncio.client import connect

from pixelhub.api import create_app

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.config import BootConfig

BRIDGE_SRC = Path(__file__).resolve().parent.parent / "bridge" / "src"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


async def test_replayed_race_reaches_the_app(  # noqa: PLR0915 - one story, start to finish
    make_boot: Callable[..., BootConfig],
) -> None:
    sys.path.insert(0, str(BRIDGE_SRC))
    try:
        from pixelhub_bridge.replay import replay_runner  # type: ignore[import-not-found]  # noqa: PLC0415
        from pixelhub_bridge.throttle import Rates  # type: ignore[import-not-found]  # noqa: PLC0415
        from pixelhub_bridge.transport import Transport  # type: ignore[import-not-found]  # noqa: PLC0415
    finally:
        sys.path.remove(str(BRIDGE_SRC))

    port = _free_port()
    app = create_app(make_boot(port=port, fixed_time=None))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    serving = asyncio.create_task(server.serve())
    base = f"http://127.0.0.1:{port}"
    try:
        while not server.started:  # noqa: ASYNC110 - uvicorn offers no event
            await asyncio.sleep(0.02)
        hub = app.state.hub
        async with httpx.AsyncClient(base_url=base, headers={"Origin": base}) as client:
            setup = await client.post(
                "/api/setup",
                json={"code": hub.auth.setup_code, "password": "correct horse battery"},
            )
            assert setup.status_code == 200, setup.text
            created = await client.post("/api/sim-bridge/tokens", json={"name": "Replay"})
            token = created.json()["token"]

            # 150 s of race in virtual time, sent as fast as the transport drains it
            now = 0.0
            runner, _ = replay_runner("iracing", lambda: now, Rates(telemetry_hz=10))
            transport = Transport(base, token, mode="websocket", rng=lambda: 0.0)
            sending = asyncio.create_task(transport.run())
            while now < 150.0:
                for message in runner.step(now):
                    transport.offer(message)
                now = round(now + runner.interval, 6)
                if int(now * 30) % 15 == 0:
                    await asyncio.sleep(0)
            for _ in range(200):
                state = hub.sim_bridge.state("iracing")
                if state and state.telemetry and state.telemetry.value.lap >= 14:
                    break
                await asyncio.sleep(0.02)
            assert state is not None
            assert state.sim_running
            assert state.session is not None
            assert state.session.value.track_name == "Road Atlanta"
            assert transport.status.state == "connected"

            shown = await client.post("/api/display/active", json={"app": "iracing"})
            assert shown.status_code == 200, shown.text
            viewer = await connect(f"ws://127.0.0.1:{port}/ws/display")  # a display: the app runs
            hello = json.loads(await viewer.recv())
            assert hello["app"] == "iracing"
            for _ in range(100):
                app_state = (await client.get("/api/apps/iracing/state")).json()
                if app_state["state"] and app_state["state"]["running"]:
                    break
                for message in runner.step(now):  # keep the sim "running"
                    transport.offer(message)
                now = round(now + 0.1, 6)
                await asyncio.sleep(0.05)
            assert app_state["state"], app_state
            assert app_state["state"]["telemetry"]["lap"] >= 13
            assert app_state["state"]["track"] == "Road Atlanta"
            frame = b""
            while len(frame) != hello["width"] * hello["height"] * 3:
                received = await viewer.recv()
                frame = received if isinstance(received, bytes) else b""
            image = Image.frombytes("RGB", (hello["width"], hello["height"]), frame)
            assert image.getbbox() is not None
            await viewer.close()
            bridges = (await client.get("/api/sim-bridge")).json()["bridges"]
            assert bridges[0]["connected"]
            assert bridges[0]["accepted"] > 20
            assert bridges[0]["sims"][0]["running"]
            transport.stop()
            await asyncio.wait_for(sending, 5)
    finally:
        server.should_exit = True
        await asyncio.wait_for(serving, 10)
