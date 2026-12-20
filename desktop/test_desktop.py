"""Offline stream checks, plus an opt-in native window check on desktop machines."""

# ruff: noqa: PT009, PT027  # Standalone companion tests use stdlib unittest.
from __future__ import annotations

import json
import os
import tkinter as tk
import unittest
from threading import Event, Thread

from pixelhub_desktop import Viewer, endpoint, fit, frames
from websockets.sync.server import ServerConnection, serve

HELLO = json.dumps({"type": "hello", "protocol": 1, "app": "clock", "width": 2, "height": 1})
RGB = bytes((255, 50, 70, 5, 8, 12))


class DesktopTests(unittest.TestCase):
    def test_safe_source_selection(self) -> None:
        self.assertEqual(
            endpoint("http://127.0.0.1:8080/", target="main"), "ws://127.0.0.1:8080/ws/display"
        )
        self.assertEqual(
            endpoint("https://example.org/ph", target="dev_12345678"),
            "wss://example.org/ph/ws/display?target=dev_12345678",
        )
        self.assertEqual(
            endpoint("http://localhost", app="clock&x"), "ws://localhost/ws/display?app=clock%26x"
        )
        for invalid in ("file:///tmp/no", "http://user@localhost", "http://localhost?q=1"):
            with self.assertRaises(ValueError):
                endpoint(invalid)
        with self.assertRaises(ValueError):
            endpoint("http://localhost", target="main", app="clock")

    def test_resolution_changes_and_aspect_ratio(self) -> None:
        rotated = json.dumps(
            {"type": "hello", "protocol": 1, "width": 1, "height": 2, "app": "sky"}
        )
        a, b = frames(iter([HELLO, RGB, rotated, RGB]))
        self.assertEqual(a.image.getpixel((0, 0)), (255, 50, 70))
        self.assertEqual(b.image.getpixel((0, 1)), (5, 8, 12))
        self.assertEqual((a.app, b.app), ("clock", "sky"))
        self.assertEqual(fit(a.image.size, (200, 180)), (200, 100))
        self.assertEqual(fit(b.image.size, (200, 180)), (90, 180))

    def test_bad_streams(self) -> None:
        cases: tuple[list[bytes | str], ...] = (
            [RGB],
            [HELLO, b""],
            ["[]"],
            [HELLO.replace('"width": 2', '"width": 0')],
        )
        for messages in cases:
            with self.assertRaises(ValueError):
                list(frames(iter(messages)))

    @unittest.skipUnless(os.environ.get("PIXELHUB_DESKTOP_UI"), "Needs a desktop session")
    def test_desktop(self) -> None:
        stop = Event()

        def stream(connection: ServerConnection) -> None:
            connection.send(HELLO)
            connection.send(RGB)
            stop.wait(5)

        with serve(stream, "127.0.0.1", 0) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            root = tk.Tk()
            port = server.socket.getsockname()[1]
            viewer = Viewer(root, endpoint(f"http://127.0.0.1:{port}"), 384)
            try:
                root.after(800, root.quit)
                root.mainloop()
                self.assertTrue(root.attributes("-topmost"))
                self.assertEqual(root.title(), "PixelHub · clock")
                self.assertIsNotNone(viewer.photo)
                self.assertEqual(root.winfo_width(), 2 * root.winfo_height())
                viewer.pin()
                root.update()
                self.assertFalse(root.attributes("-topmost"))
            finally:
                viewer.close()
                stop.set()
                server.shutdown()
                thread.join(timeout=2)
