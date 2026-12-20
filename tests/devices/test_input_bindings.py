"""Input behaviour is shared between upright emulator gestures and rotating panels."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from pixelhub.apps import BUILTIN_APPS
from pixelhub.devices.targets import TargetSettings
from tests.apiclient import hub_of, running, wait_for
from tests.devicekit import CounterApp, pair

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.config import BootConfig


@pytest.mark.parametrize("bad", [{"tap": "restart"}, {"mouse": "home"}, {"left": ""}])
def test_bindings_are_limited_to_protocol_controls(bad: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        TargetSettings.model_validate({"input_bindings": bad})


def test_bindings_survive_restart_and_only_affect_their_screen(
    make_boot: Callable[..., BootConfig],
) -> None:
    boot = make_boot()
    CounterApp.inputs = []
    settings = {
        "orientation": 90,
        "input_bindings": {
            "swipe_up": "previous",
            "tap": "ignore",
            "user1": "next",
            "long_press": "select",
        },
    }
    with running(boot, builtins=(*BUILTIN_APPS, CounterApp)) as client:
        device, uid = pair(client, "lcd-800x480")
        path = f"/api/targets/{uid}"
        assignment = {"kind": "app", "app": "counter"}
        response = client.put(path, json={"assignment": assignment, "settings": settings})
        assert response.status_code == 200, response.text
        runtime = hub_of(client).targets.get(uid)
        assert runtime is not None
        wait_for(lambda: runtime.app == "counter")
        # After a clockwise quarter turn a native left swipe points up.
        events = [
            {"kind": "tap", "x": 1, "y": 2, "t_ms": 0},
            {"kind": "long_press", "x": 5, "y": 10, "t_ms": 1},
            {
                "kind": "swipe",
                "direction": "left",
                "x": 300,
                "y": 1,
                "x_end": 4,
                "y_end": 1,
                "t_ms": 2,
            },
            {"kind": "button", "button": "user1", "action": "press", "t_ms": 3},
            {"kind": "button", "button": "user1", "action": "release", "t_ms": 4},
        ]
        assert device.send_input(events) == 204
        assert [(e.action, e.x, e.y) for e in CounterApp.inputs] == [
            ("select", 469, 5),
            ("previous", None, None),
            ("next", None, None),
        ]
        simulated = {
            "events": [
                {"kind": "button", "button": "user1"},
                {"kind": "swipe", "direction": "up"},
                {"kind": "tap", "x": 10, "y": 20},
            ]
        }
        reply = client.post(path + "/input", json=simulated)
        assert len(reply.json()["results"]) == 2
        assert [(e.action, e.target) for e in CounterApp.inputs[-2:]] == [
            ("next", uid),
            ("previous", uid),
        ]
        second = client.post("/api/targets/virtual", json={"profile": "lcd-800x480"}).json()["id"]
        client.put(f"/api/targets/{second}", json={"assignment": assignment})
        second_runtime = hub_of(client).targets.get(second)
        assert second_runtime is not None
        wait_for(lambda: second_runtime.app == "counter")
        reply = client.post(f"/api/targets/{second}/input", json=simulated)
        assert len(reply.json()["results"]) == 1
        assert CounterApp.inputs[-1].action == "select"
        assert CounterApp.inputs[-1].target == second
    with running(boot, builtins=(*BUILTIN_APPS, CounterApp)) as client:
        assert client.get(path).json()["settings"]["input_bindings"] == settings["input_bindings"]
        client.put(path, json={"settings": {"accept_input": False}})
        assert client.post(path + "/input", json=simulated).json() == {"results": []}
