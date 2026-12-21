# /// script
# requires-python = ">=3.11"
# dependencies = ["Pillow>=11,<13", "websockets>=15,<16"]
# ///
"""A small floating window for PixelHub's public, read-only display stream."""

from __future__ import annotations

import argparse
import json
import tkinter as tk
from collections import Counter, deque
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from http.cookies import CookieError, SimpleCookie
from ssl import SSLCertVerificationError
from threading import Event, Thread
from tkinter import ttk
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

from PIL import Image, ImageTk
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException
from websockets.sync.client import ClientConnection, connect

MAX_SIDE = 4096
MAX_BYTES = MAX_SIDE * MAX_SIDE * 3
MIN_WIDTH, MAX_WIDTH = 128, 1600
RETRY_SECONDS = 3
POLICY_VIOLATION = 1008
MIN_NOTICE_HEIGHT = 110


def endpoint(hub: str, *, target: str = "", app: str = "") -> str:
    """Keep the viewer on the read-only endpoint, including when behind a URL prefix."""
    parsed = urlsplit(hub)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or any(char.isspace() for char in hub)
        or "\\" in hub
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
class Source:
    label: str = "Main display"
    kind: str = "Main"
    key: str = ""

    def url(self, hub: str) -> str:
        if self.kind == "App":
            return endpoint(hub, app=self.key)
        return endpoint(hub, target=self.key)


def sources(targets: object, apps: object) -> list[Source]:
    """Keep only public stream IDs and human names from the two responses."""
    if not isinstance(targets, list) or not isinstance(apps, list):
        raise TypeError("Invalid catalogue")
    choices = [Source()]
    names = Counter(row.get("name") for row in targets if isinstance(row, dict))
    for row in targets:
        if not isinstance(row, dict) or row.get("kind") not in ("device", "virtual"):
            continue
        name, key = row.get("name"), row.get("id")
        if isinstance(name, str) and isinstance(key, str) and key:
            label = name if names[name] == 1 else f"{name} ({key})"
            choices.append(Source(label, row["kind"].capitalize(), key))
    previews = []
    for row in apps:
        if not isinstance(row, dict) or not row.get("enabled") or not row.get("renderable"):
            continue
        info, key = row.get("manifest"), row.get("id")
        if isinstance(info, dict) and isinstance(key, str) and key:
            previews.append(Source(str(info.get("name") or key), "App", key))
    return choices + sorted(previews, key=lambda s: s.label.casefold())


def discover(hub: str) -> list[Source]:
    """One temporary same-hub session. Never follow redirects or reuse browser cookies."""
    endpoint(hub)
    parsed = urlsplit(hub)
    connection = HTTPSConnection if parsed.scheme == "https" else HTTPConnection
    prefix = parsed.path.rstrip("/") + "/api/"
    headers = {"Content-Type": "application/json"}

    def request(method: str, resource: str) -> object:
        conn = connection(parsed.netloc, timeout=5)
        try:
            conn.request(method, prefix + resource, None if method == "GET" else b"{}", headers)
            with conn.getresponse() as response:
                if response.status not in (200, 204):
                    raise ValueError("Catalogue unavailable")
                if method == "POST":
                    cookies = SimpleCookie(response.getheader("Set-Cookie", ""))
                    if "pixelhub_session" not in cookies:
                        raise ValueError("Session unavailable")
                    headers["Cookie"] = cookies["pixelhub_session"].OutputString(attrs=[])
                if method == "GET":
                    return json.loads(response.read(4 * 1024 * 1024))
                return None
        finally:
            conn.close()

    request("POST", "session")
    try:
        return sources(request("GET", "targets"), request("GET", "apps"))
    finally:
        with suppress(OSError, HTTPException, ValueError):
            request("DELETE", "session")


class Picker(tk.Toplevel):
    """Editing and refreshing the list do not change the current stream."""

    def __init__(self, viewer: Viewer) -> None:
        super().__init__(viewer.root)
        self.viewer = viewer
        self.title("PixelHub · Choose source")
        self.transient(viewer.root)
        self.attributes("-topmost", viewer.pinned.get())
        self.minsize(400, 375)
        self.hub = tk.StringVar(self, viewer.hub)
        self.query = tk.StringVar(self)
        self.notice = tk.StringVar(self)
        self.options = [Source()]
        self.matches: list[Source] = []
        self.results: deque[list[Source] | str] = deque()
        panel = ttk.Frame(self, padding=15)
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(4, weight=1)
        ttk.Label(panel, text="Hub address").grid(row=0, column=0, sticky="w")
        address = ttk.Entry(panel, textvariable=self.hub, width=41)
        address.grid(row=1, column=0, sticky="ew", pady=(4, 8))
        self.refresh = ttk.Button(panel, text="Load", command=self.load)
        self.refresh.grid(row=1, column=1, sticky="e", pady=(4, 8))
        address.bind("<Return>", lambda _: self.load())
        ttk.Label(panel, text="Find a display or app").grid(row=2, column=0, sticky="w")
        search = ttk.Entry(panel, textvariable=self.query)
        search.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(4, 8))
        self.list = ttk.Treeview(
            panel, columns=("name", "type"), show="headings", height=9, selectmode="browse"
        )
        self.list.heading("name", text="Source", anchor="w")
        self.list.heading("type", text="Type", anchor="w")
        self.list.column("name", width=290)
        self.list.column("type", width=94, stretch=False)
        bar = ttk.Scrollbar(panel, orient="vertical", command=self.list.yview)
        self.list.configure(yscrollcommand=bar.set)
        self.list.grid(row=4, column=0, columnspan=2, sticky="nsew", padx=(0, 16))
        bar.grid(row=4, column=1, sticky="nse")
        self.list.bind(
            "<Double-Button-1>", lambda e: self.apply() if self.list.identify_row(e.y) else None
        )
        self.list.bind("<Return>", lambda _: self.apply())
        search.bind("<Return>", lambda _: self.apply())
        self.bind("<Escape>", lambda _: self.destroy())
        ttk.Label(panel, textvariable=self.notice, wraplength=350).grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(9, 3)
        )
        ttk.Label(panel, text="Only this window changes. Your displays keep playing.").grid(
            row=6, column=0, columnspan=2, sticky="w", pady=(0, 10)
        )
        ttk.Button(panel, text="Cancel", command=self.destroy).grid(row=7, column=0, sticky="w")
        self.show = ttk.Button(panel, text="Show", command=self.apply)
        self.show.grid(row=7, column=1, sticky="e")
        self.query.trace_add("write", self.filter)
        self.hub.trace_add("write", self.changed)
        self.load()
        self.after(75, self.poll)
        search.focus_set()

    def changed(self, *_: str) -> None:
        self.results = deque()
        self.refresh.state(["!disabled"])
        self.options = [Source()]
        self.query.set("")
        self.notice.set("Load choices from a trusted hub or show its main display.")

    def load(self) -> None:
        if self.refresh.instate(["disabled"]):
            return
        hub = self.hub.get().strip()
        try:
            endpoint(hub)
        except ValueError:
            self.notice.set("Enter the hub address, for example http://127.0.0.1:8080")
            return
        self.refresh.state(["disabled"])
        self.notice.set("Loading displays and apps…")
        self.filter()
        Thread(target=load_choices, args=(hub, self.results), daemon=True).start()

    def poll(self) -> None:
        if self.results:
            result = self.results.popleft()
            self.refresh.state(["!disabled"])
            if isinstance(result, str):
                self.notice.set(result)
            else:
                self.options = result
                self.notice.set("Showing the main display only.")
                self.filter()
        self.after(75, self.poll)

    def filter(self, *_: str) -> None:
        query = self.query.get().casefold().strip()
        self.matches = [
            s for s in self.options if query in f"{s.label} {s.key} {s.kind}".casefold()
        ]
        self.list.delete(*self.list.get_children())
        self.show.state(["!disabled" if self.matches else "disabled"])
        current = 0
        for index, source in enumerate(self.matches):
            self.list.insert("", "end", iid=str(index), values=(source.label, source.kind))
            if (
                self.hub.get().strip() == self.viewer.hub
                and source.url(self.viewer.hub) == self.viewer.url
            ):
                current = index
        if len(self.options) > 1 and not self.refresh.instate(["disabled"]):
            if not self.matches:
                self.notice.set("No matches. Try another name or clear the search.")
            elif not query:
                self.notice.set(
                    f"{len(self.options)} sources available. Use Load to refresh the list."
                )
            else:
                self.notice.set("Press Return to show the selected source.")
        if self.matches:
            self.list.selection_set(str(current))
            self.list.focus(str(current))
            self.list.see(str(current))

    def apply(self) -> None:
        if not self.list.selection():
            return
        source = self.matches[int(self.list.selection()[0])]
        hub = self.hub.get().strip()
        try:
            url = source.url(hub)
        except ValueError:
            self.notice.set("Enter the hub address, for example http://127.0.0.1:8080")
            return
        self.viewer.start(hub, url, source.label)
        self.destroy()


def load_choices(hub: str, results: deque[list[Source] | str]) -> None:
    try:
        results.append(discover(hub))
    except SSLCertVerificationError:
        results.append("Check the HTTPS certificate and hub address.")
    except (OSError, HTTPException, ValueError, TypeError, CookieError):
        results.append("Check the hub is running and the address is correct. Then click Load.")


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


def messages(stream: ClientConnection, stop: Event) -> Iterator[str | bytes]:
    """An unchanged e-paper stream can be quiet indefinitely. Let it stop promptly."""
    while not stop.is_set():
        try:
            yield stream.recv(timeout=0.5)
        except TimeoutError:
            continue


def follow(url: str, updates: deque[Frame | str], stop: Event) -> None:
    """Keep the UI thread free. The latest frame replaces any still waiting to be shown."""
    while not stop.is_set():
        try:
            with connect(
                url, open_timeout=5, close_timeout=1, max_size=MAX_BYTES, max_queue=2, proxy=None
            ) as stream:
                for frame in frames(messages(stream, stop)):
                    updates.append(frame)
        except ConnectionClosed as exc:
            if exc.rcvd and exc.rcvd.code == POLICY_VIOLATION:
                updates.append("Source unavailable\nChoose another source")
                return
            status = "Disconnected"
        except SSLCertVerificationError:
            status = "Check HTTPS certificate"
        except InvalidStatus:
            status = "Check hub address"
        except (OSError, WebSocketException):
            status = "Cannot reach hub"
        except ValueError:
            status = "Unexpected stream"
        else:
            return
        updates.append(status + " · retrying\nUse Source to check the address")
        stop.wait(RETRY_SECONDS)


def fit(size: tuple[int, int], box: tuple[int, int]) -> tuple[int, int]:
    w, h = size
    scale = min(box[0] / w, box[1] / h)
    return max(1, round(w * scale)), max(1, round(h * scale))


class Viewer:
    def __init__(self, root: tk.Tk, url: str, width: int) -> None:
        self.root = root
        self.root.withdraw()
        self.root.title("PixelHub · Connecting")
        self.root.minsize(MIN_WIDTH, 64)
        self.root.attributes("-topmost", 1)
        self.picker: Picker | None = None
        self.controls = ttk.Frame(root, padding=2)
        self.controls.pack(side="bottom", fill="x")
        ttk.Button(self.controls, text="Source…", width=7, command=self.choose).pack(side="left")
        self.pinned = tk.BooleanVar(root, value=True)
        ttk.Checkbutton(
            self.controls, text="Pin", variable=self.pinned, command=self.apply_pin
        ).pack(side="right", padx=3)
        self.label = ttk.Label(self.controls, text="", anchor="center", width=1)
        self.label.pack(fill="x", expand=True)
        root.update_idletasks()
        self.root.geometry(f"{width}x{width // 2 + self.controls.winfo_reqheight()}")
        self.canvas = tk.Canvas(root, background="#06080a", highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.image = self.canvas.create_image(0, 0, anchor=tk.CENTER)
        self.status = self.canvas.create_text(
            0, 0, text="Connecting…", fill="#ffbf57", justify="center"
        )
        self.frame: Frame | None = None
        self.photo: ImageTk.PhotoImage | None = None
        self.stop = Event()
        self.updates: deque[Frame | str] = deque(maxlen=1)
        self.canvas.bind("<Configure>", self.redraw)
        self.root.bind("<Escape>", self.close)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<KeyPress-s>", self.choose)
        self.root.bind("<KeyPress-p>", self.pin)
        self.root.bind("<KeyPress-f>", self.fit_window)
        self.menu = tk.Menu(root, tearoff=False)
        self.menu.add_command(label="Choose source…", accelerator="S", command=self.choose)
        self.menu.add_command(label="Reconnect", command=self.retry)
        self.menu.add_separator()
        self.menu.add_command(label="Toggle always on top     P", command=self.pin)
        self.menu.add_command(label="Fit to display                  F", command=self.fit_window)
        self.menu.add_separator()
        self.menu.add_command(label="Close                          Esc", command=self.close)
        self.canvas.bind("<Button-3>", self.popup)
        self.canvas.bind("<Button-2>", self.popup)
        self.canvas.bind("<Control-Button-1>", self.popup)
        parsed = urlsplit(url)
        hub = urlunsplit(
            (
                "https" if parsed.scheme == "wss" else "http",
                parsed.netloc,
                parsed.path.removesuffix("/ws/display"),
                "",
                "",
            )
        )
        params = parse_qs(parsed.query)
        label = params.get("target") or params.get("app") or ["Main display"]
        self.start(hub, url, label[0])
        self.root.deiconify()
        self.root.after(33, self.poll)

    def choose(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        if self.picker is None or not self.picker.winfo_exists():
            self.picker = Picker(self)
        self.picker.lift()

    def retry(self) -> None:
        self.start(self.hub, self.url, self.label.cget("text"))

    def start(self, hub: str, url: str, label: str) -> None:
        self.stop.set()
        self.hub = hub
        self.url = url
        self.label.configure(text=label)
        self.stop = Event()
        self.updates = deque(["Connecting…"], maxlen=1)
        Thread(target=follow, args=(url, self.updates, self.stop), daemon=True).start()

    def popup(self, event: tk.Event[tk.Canvas]) -> None:
        self.menu.tk_popup(event.x_root, event.y_root)

    def pin(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        self.pinned.set(not self.pinned.get())
        self.apply_pin()

    def apply_pin(self) -> None:
        self.root.attributes("-topmost", self.pinned.get())

    def fit_window(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        if self.frame is not None:
            box = (self.root.winfo_width(), self.root.winfo_screenheight() * 3 // 4)
            width, height = fit(self.frame.image.size, box)
            self.root.geometry(f"{width}x{height + self.controls.winfo_reqheight()}")

    def close(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        self.stop.set()
        self.root.destroy()

    def poll(self) -> None:
        if self.updates:
            update = self.updates.popleft()
            if isinstance(update, str):
                self.frame = None
                self.root.title("PixelHub · " + update.splitlines()[0])
                if self.canvas.winfo_height() < MIN_NOTICE_HEIGHT and "\n" in update:
                    self.root.geometry(f"{max(230, self.root.winfo_width())}x145")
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
        self.canvas.itemconfigure(self.status, width=max(1, w - 12))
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
