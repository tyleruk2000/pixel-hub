"""Offline stream checks, plus an opt-in native window check on desktop machines."""

# ruff: noqa: PT009, PT027  # Standalone companion tests use stdlib unittest.
from __future__ import annotations

import json
import os
import tkinter as tk
import unittest
from collections import deque
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Event, Thread
from unittest.mock import patch

from pixelhub_desktop import Frame, Source, Viewer, discover, endpoint, fit, follow, frames, sources
from websockets.exceptions import ConnectionClosed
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

    def test_source_choices(self) -> None:
        targets = [
            {"id": "main", "kind": "main", "name": "Main"},
            {"id": "virt_1", "kind": "virtual", "name": "Desk"},
            {"id": "virt_2", "kind": "virtual", "name": "Desk"},
            {"id": "dev_3", "kind": "device", "name": "Hallway"},
        ]
        apps = [
            {"id": "time", "manifest": {"name": "Clock"}, "enabled": True, "renderable": True},
            {"id": "other", "manifest": {"name": "Hidden"}, "enabled": False, "renderable": True},
        ]
        choices = sources(targets, apps)
        self.assertEqual(choices[0].url("https://hub/ph"), "wss://hub/ph/ws/display")
        self.assertEqual(len(choices), 5)
        self.assertNotEqual(choices[1].label, choices[2].label)
        self.assertEqual(choices[1].url("http://hub"), "ws://hub/ws/display?target=virt_1")
        self.assertEqual(choices[-1].url("http://hub"), "ws://hub/ws/display?app=time")
        self.assertEqual(choices[-1].label, "Clock")
        with self.assertRaises(TypeError):
            sources({}, apps)

    def test_catalogue_uses_temporary_session(self) -> None:
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def handle_api(self) -> None:
                calls.append((self.command, self.path, self.headers.get("Cookie")))
                self.send_response(200)
                if self.command == "POST":
                    self.send_header("Set-Cookie", "pixelhub_session=temporary; Path=/; HttpOnly")
                self.end_headers()
                self.wfile.write(b"[]" if self.command == "GET" else b"{}")

            do_GET = do_POST = do_DELETE = handle_api  # noqa: N815

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                self.assertEqual(len(discover(f"http://127.0.0.1:{server.server_port}/hub")), 1)
            finally:
                server.shutdown()
                thread.join(timeout=2)
        self.assertEqual(
            [method for method, path, cookie in calls], ["POST", "GET", "GET", "DELETE"]
        )
        self.assertEqual(
            [path for method, path, cookie in calls],
            ["/hub/api/session", "/hub/api/targets", "/hub/api/apps", "/hub/api/session"],
        )
        self.assertIsNone(calls[0][2])
        self.assertTrue(all(c == "pixelhub_session=temporary" for _, _, c in calls[1:]))

    def test_retry_and_idle_stream_stop(self) -> None:
        received = Event()
        attempts = []

        class Inbox(deque):
            def append(self, update: Frame | str) -> None:
                super().append(update)
                if isinstance(update, Frame):
                    received.set()

        updates = Inbox(maxlen=3)
        stop = Event()

        def stream(connection: ServerConnection) -> None:
            attempts.append(True)
            if len(attempts) == 1:
                connection.close(1001)
                return
            connection.send(HELLO)
            connection.send(RGB)
            with suppress(ConnectionClosed):
                connection.recv(timeout=4)

        with serve(stream, "127.0.0.1", 0) as server:
            service = Thread(target=server.serve_forever, daemon=True)
            service.start()
            url = endpoint(f"http://127.0.0.1:{server.socket.getsockname()[1]}")
            viewer = Thread(target=follow, args=(url, updates, stop), daemon=True)
            try:
                with patch("pixelhub_desktop.RETRY_SECONDS", 0.05):
                    viewer.start()
                    self.assertTrue(received.wait(timeout=3))
                    stop.set()
                    viewer.join(timeout=2)
                    self.assertFalse(viewer.is_alive())
                    self.assertIn("retrying", updates[0])
                    self.assertIsInstance(updates[-1], Frame)
            finally:
                stop.set()
                server.shutdown()
                service.join(timeout=2)

    def test_unknown_source_stops_retrying(self) -> None:
        def reject(connection: ServerConnection) -> None:
            connection.close(1008, "unknown display")

        with serve(reject, "127.0.0.1", 0) as server:
            service = Thread(target=server.serve_forever, daemon=True)
            service.start()
            url = endpoint(f"http://127.0.0.1:{server.socket.getsockname()[1]}", target="unknown")
            updates = deque()
            stop = Event()
            viewer = Thread(target=follow, args=(url, updates, stop), daemon=True)
            try:
                viewer.start()
                viewer.join(timeout=2)
                self.assertFalse(viewer.is_alive())
                self.assertIn("Source unavailable", updates[0])
            finally:
                stop.set()
                server.shutdown()
                service.join(timeout=2)

    @unittest.skipUnless(os.environ.get("PIXELHUB_DESKTOP_UI"), "Needs a desktop session")
    def test_source_picker(self) -> None:
        root = tk.Tk()
        viewer = Viewer(root, endpoint("http://127.0.0.1:1"), 384)
        try:
            with patch(
                "pixelhub_desktop.discover",
                return_value=[
                    Source(),
                    Source("Kitchen", "Virtual", "virt_1"),
                    Source("Clock", "App", "clock"),
                ],
            ):
                viewer.choose()
                root.after(300, root.quit)
                root.mainloop()
                picker = viewer.picker
                self.assertEqual(len(picker.options), 3)
                picker.query.set("UNKNOWN")
                self.assertTrue(picker.show.instate(["disabled"]))
                picker.query.set("Kitch")
                self.assertEqual(len(picker.matches), 1)
                self.assertNotIn("target", viewer.url)
                old_stop = viewer.stop
                picker.apply()
                self.assertTrue(old_stop.is_set())
                self.assertIn("target=virt_1", viewer.url)
                viewer.choose()
                root.after(300, root.quit)
                root.mainloop()
                picker = viewer.picker
                picker.hub.set("http://user@localhost")
                self.assertEqual(picker.options, [Source()])
                picker.apply()
                self.assertIn("Enter the hub address", picker.notice.get())
                self.assertIn("target=virt_1", viewer.url)
                picker.hub.set("http://127.0.0.1:2")
                picker.load()
                root.after(300, root.quit)
                root.mainloop()
                picker.query.set("clock")
                picker.apply()
                self.assertEqual(viewer.url, "ws://127.0.0.1:2/ws/display?app=clock")
        finally:
            viewer.close()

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
                self.assertEqual(viewer.canvas.winfo_width(), 384)
                self.assertEqual(viewer.canvas.winfo_width(), 2 * viewer.canvas.winfo_height())
                viewer.pin()
                root.update()
                self.assertFalse(root.attributes("-topmost"))
            finally:
                viewer.close()
                stop.set()
                server.shutdown()
                thread.join(timeout=2)
