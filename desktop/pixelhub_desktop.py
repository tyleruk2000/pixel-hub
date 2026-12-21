# /// script
# requires-python = ">=3.11"
# dependencies = ["Pillow>=11,<13", "websockets>=15,<16"]
# ///
"""A small floating window for PixelHub's public, read-only display stream."""

from __future__ import annotations

import argparse
import json
import tkinter as tk
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from threading import Event, Thread
from urllib.parse import urlencode, urlsplit, urlunsplit

from PIL import Image, ImageTk
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

MAX_SIDE = 4096
MAX_BYTES = MAX_SIDE * MAX_SIDE * 3
MIN_WIDTH, MAX_WIDTH = 128, 1600
RETRY_SECONDS = 3


def endpoint(hub: str, *, target: str = "", app: str = "") -> str:
    """Keep the viewer on the read-only endpoint, including when behind a URL prefix."""
    parsed = urlsplit(hub)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.query
        or parsed.fragment
        or parsed.port == 0
    ):
        raise ValueError("Enter an HTTP or HTTPS hub address without credentials or a query.")
    if app and target:
        raise ValueError("Choose a display or a single app.")
    params = {"app": app} if app else {"target": target} if target and target != "main" else {}
    scheme = "wss" if parsed.scheme == "https" else "ws"
    return urlunsplit(
        (scheme, parsed.netloc, parsed.path.rstrip("/") + "/ws/display", urlencode(params), "")
    )


@dataclass(frozen=True)
class Frame:
    app: str
    image: Image.Image


def frames(messages: Iterator[str | bytes]) -> Iterator[Frame]:
    """Each hello replaces the dimensions and app of all following RGB frames."""
    size = None
    name = "PixelHub"
    for message in messages:
        if isinstance(message, str):
            hello = json.loads(message)
            if (
                not isinstance(hello, dict)
                or hello.get("type") != "hello"
                or hello.get("protocol") != 1
            ):
                raise ValueError("Unexpected stream header")
            width, height = hello.get("width"), hello.get("height")
            if (
                type(width) is not int
                or type(height) is not int
                or not 1 <= width <= MAX_SIDE
                or not 1 <= height <= MAX_SIDE
            ):
                raise ValueError("Invalid display size")
            size = width, height
            name = str(hello.get("app") or "Display")
        else:
            if size is None or len(message) != size[0] * size[1] * 3:
                raise ValueError("Invalid display frame")
            yield Frame(name, Image.frombytes("RGB", size, message))


def follow(url: str, updates: deque[Frame | str], stop: Event) -> None:
    """Keep the UI thread free. The latest frame replaces any still waiting to be shown."""
    while not stop.is_set():
        try:
            with connect(
                url, open_timeout=5, close_timeout=1, max_size=MAX_BYTES, max_queue=2, proxy=None
            ) as stream:
                for frame in frames(iter(stream)):
                    if stop.is_set():
                        return
                    updates.append(frame)
        except (OSError, ValueError, WebSocketException):
            pass
        updates.append("Offline · retrying")
        stop.wait(RETRY_SECONDS)


def fit(size: tuple[int, int], box: tuple[int, int]) -> tuple[int, int]:
    w, h = size
    scale = min(box[0] / w, box[1] / h)
    return max(1, round(w * scale)), max(1, round(h * scale))


class Viewer:
    def __init__(self, root: tk.Tk, url: str, width: int) -> None:
        self.root = root
        self.root.title("PixelHub · Connecting")
        self.root.minsize(MIN_WIDTH, 64)
        self.root.attributes("-topmost", 1)
        self.root.geometry(f"{width}x{width // 2}")
        self.canvas = tk.Canvas(root, background="#06080a", highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.image = self.canvas.create_image(0, 0, anchor=tk.CENTER)
        self.status = self.canvas.create_text(0, 0, text="Connecting…", fill="#ffbf57")
        self.frame: Frame | None = None
        self.photo: ImageTk.PhotoImage | None = None
        self.stop = Event()
        self.updates: deque[Frame | str] = deque(maxlen=1)
        self.canvas.bind("<Configure>", self.redraw)
        self.root.bind("<Escape>", self.close)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<KeyPress-p>", self.pin)
        self.root.bind("<KeyPress-f>", self.fit_window)
        self.menu = tk.Menu(root, tearoff=False)
        self.menu.add_command(label="Toggle always on top     P", command=self.pin)
        self.menu.add_command(label="Fit to display                  F", command=self.fit_window)
        self.menu.add_separator()
        self.menu.add_command(label="Close                          Esc", command=self.close)
        self.canvas.bind("<Button-3>", self.popup)
        self.canvas.bind("<Button-2>", self.popup)
        self.canvas.bind("<Control-Button-1>", self.popup)
        Thread(target=follow, args=(url, self.updates, self.stop), daemon=True).start()
        self.root.after(33, self.poll)

    def popup(self, event: tk.Event[tk.Canvas]) -> None:
        self.menu.tk_popup(event.x_root, event.y_root)

    def pin(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        self.root.attributes("-topmost", not self.root.attributes("-topmost"))

    def fit_window(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        if self.frame is not None:
            box = (self.root.winfo_width(), self.root.winfo_screenheight() * 3 // 4)
            width, height = fit(self.frame.image.size, box)
            self.root.geometry(f"{width}x{height}")

    def close(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        self.stop.set()
        self.root.destroy()

    def poll(self) -> None:
        if self.updates:
            update = self.updates.popleft()
            if isinstance(update, str):
                self.frame = None
                self.root.title(f"PixelHub · {update}")
                self.canvas.itemconfigure(self.image, state="hidden")
                self.canvas.itemconfigure(self.status, text=update)
            else:
                resize = self.frame is None or self.frame.image.size != update.image.size
                self.frame = update
                self.root.title(f"PixelHub · {update.app}")
                self.canvas.itemconfigure(self.status, text="")
                if resize:
                    self.fit_window()
                self.redraw()
        self.root.after(33, self.poll)

    def redraw(self, _event: tk.Event[tk.Canvas] | None = None) -> None:
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        self.canvas.coords(self.status, w // 2, h // 2)
        if self.frame is None:
            return
        source = self.frame.image
        scaled = source.resize(fit(source.size, (w, h)), Image.Resampling.NEAREST)
        self.photo = ImageTk.PhotoImage(scaled, master=self.root)
        self.canvas.coords(self.image, w // 2, h // 2)
        self.canvas.itemconfigure(self.image, image=self.photo, state="normal")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hub", default="http://127.0.0.1:8080", help="PixelHub base URL")
    parser.add_argument("--width", type=int, default=384, help="Starting window width")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--target", default="", help="Managed display ID")
    choice.add_argument("--app", default="", help="Preview a single app by ID")
    args = parser.parse_args()
    if not MIN_WIDTH <= args.width <= MAX_WIDTH:
        parser.error(f"Width must be between {MIN_WIDTH} and {MAX_WIDTH}.")
    try:
        url = endpoint(args.hub, target=args.target, app=args.app)
    except ValueError as exc:
        parser.error(str(exc))
    root = tk.Tk()
    Viewer(root, url, args.width)
    root.mainloop()


if __name__ == "__main__":
    main()
