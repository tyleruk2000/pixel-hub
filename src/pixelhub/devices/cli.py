"""``pixelhub virtual-device``: run the reference device client against a server."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_UNPAIRED = 3


def add_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser(
        "virtual-device",
        help="run a virtual network display that pairs with a PixelHub server",
        description="Speaks the device protocol (docs/display-protocol.md) like firmware: "
        "shows a pairing code to enter in Devices, then pulls or streams frames and writes "
        "them as PNG files.",
    )
    parser.add_argument("--server", required=True, help="base URL, e.g. http://pixelhub.local:8080")
    parser.add_argument(
        "--profile",
        default="eink-792x272",
        help="display profile, e.g. lcd-800x480 (default: %(default)s)",
    )
    parser.add_argument(
        "--state",
        type=Path,
        help="file keeping the device token (mode 0600; default: ./virtual-<profile>.json)",
    )
    parser.add_argument("--out", type=Path, help="directory for frame PNGs (default: none)")
    parser.add_argument(
        "--mode",
        choices=("auto", "pull", "push"),
        default="auto",
        help="default: the server's choice",
    )
    parser.add_argument("--frames", type=int, help="stop after this many frames (default: run on)")
    parser.add_argument("--device-id", help="the id the device reports (default: from the profile)")
    parser.set_defaults(handler=run)


def _say(message: str) -> None:
    print(message, flush=True)  # noqa: T201 - this command talks to its user on stdout


def run(args: argparse.Namespace) -> int:
    import logging  # noqa: PLC0415

    import httpx  # noqa: PLC0415 - keep other commands' start-up light

    from pixelhub.devices.profiles import UnknownProfileError, parse_profile  # noqa: PLC0415
    from pixelhub.devices.virtual import (  # noqa: PLC0415
        PairingFailedError,
        PullResult,
        ServerChangedError,
        UnpairedError,
        VirtualDevice,
    )
    from pixelhub.devices.wsclient import WebSocketClient  # noqa: PLC0415

    try:
        profile = parse_profile(args.profile)
    except UnknownProfileError as exc:
        print(exc, file=sys.stderr)  # noqa: T201
        return EXIT_FAILED
    caps = profile.capabilities
    if args.device_id:
        caps = caps.model_copy(update={"id": args.device_id})
    state = args.state or Path(f"virtual-{profile.id}.json")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request is noise here
    with httpx.Client(base_url=args.server.rstrip("/"), timeout=60) as http:
        device = VirtualDevice(http, caps, state_file=state)
        try:
            if device.pairing is None:
                device.pair(
                    lambda code: _say(f"Pairing code: {code}  (enter it in PixelHub > Devices)")
                )
            else:
                device.announce_capabilities()
            config = device.fetch_config()
            mode = config["mode"] if args.mode == "auto" else args.mode
            fmt, compression = config["pixel_format"], config["compression"]
            _say(f"Paired as {config['name']}: {mode}, {fmt}, {compression}")

            def saved(frame_id: int) -> None:
                path = ""
                if args.out is not None:
                    path = str(device.save_png(args.out / f"frame-{frame_id:06d}.png"))
                _say(f"Frame {frame_id} received {path}".rstrip())

            if mode == "push":
                token = device.pairing.token if device.pairing else ""
                transport = WebSocketClient.connect(
                    device.push_url(),
                    headers={"Authorization": f"Bearer {token}"},
                    subprotocols=device.subprotocols(),
                    max_message_bytes=caps.transport.max_message_bytes,
                )
                try:
                    device.push(transport, frames=args.frames, on_frame=saved)
                finally:
                    transport.close()
            else:

                def pulled(result: PullResult) -> None:
                    if result.status == 200 and result.frame_id is not None:  # noqa: PLR2004
                        saved(result.frame_id)
                    _say(f"Next wake in {result.next_poll} s")

                device.run_pull(args.frames, pulled)
        except UnpairedError as exc:
            _say(f"Unpaired by the server ({exc}); run again to pair")
            return EXIT_UNPAIRED
        except (PairingFailedError, ServerChangedError, httpx.HTTPError, ConnectionError) as exc:
            print(f"virtual device failed: {exc}", file=sys.stderr)  # noqa: T201
            return EXIT_FAILED
    return EXIT_OK
