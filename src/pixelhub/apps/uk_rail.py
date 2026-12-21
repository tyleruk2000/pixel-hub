"""UK rail departures: live National Rail departure (or arrival) boards for your
stations, with platforms, expected times, calling points, reasons and disruption
messages.

Needs a free Rail Data Marketplace (raildata.org.uk) subscription to the "Live
Departure Board" product: store its consumer key under Settings -> API credentials
as ``rdm_ldb_api_key``. Different RDM products have different URLs and keys; the
base URL is an advanced setting for pasting the exact one from your subscription.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.apps import uk_rail_hires as hires
from pixelhub.apps.uk_rail_screens import (
    COMPACT_ROW,
    ROW,
    board_title,
    departure_time,
    disrupted,
    draw_board,
    draw_detail,
    draw_message,
    expected,
    footer_calling,
    late_minutes,
)
from pixelhub.providers.raildata import (
    ATTRIBUTION,
    ATTRIBUTION_URL,
    DEFAULT_BASE_URL,
    MAX_ROWS,
    UK,
    BoardKind,
    FilterType,
    RailDataBoard,
    Service,
    StationBoard,
    normalise_base_url,
)
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    DataSubscription,
    Freshness,
    HealthStatus,
    InputEvent,
    RenderContext,
    RenderProfile,
    UpdateContext,
    draw_data_notice,
    draw_frame,
    draw_notice,
    frame_layout,
)
from pixelhub.sdk.hires import style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
    next_minute,
)
from pixelhub.sdk.screen import ACCENT, ALERT, CAUTION, GOOD
from pixelhub.sdk.widgets import page_index

SECRET = "rdm_ldb_api_key"  # noqa: S105 - a credential's name, not its value
CRS = re.compile(r"^[A-Z]{3}$")
MAX_STATIONS = 4
MESSAGE_PAGE_SECONDS = 5


class UkRailConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stations: list[str] = Field(
        default_factory=list,
        max_length=MAX_STATIONS,
        description="Station CRS codes, e.g. KGX, MAN, EDB (up to 4; they take turns). The "
        "board shows each station's name as National Rail gives it.",
    )
    board: BoardKind = Field(
        default="departures",
        description="arrivals needs the Live Arrival Board product: paste its URL in base_url "
        "and use its key.",
    )
    calling_at: str | None = Field(
        default=None,
        description="Only trains calling at this station (CRS code), e.g. LDS.",
    )
    filter_type: FilterType = Field(
        default="to",
        description="With calling_at: trains going to it (to) or coming from it (from).",
    )
    rows: int = Field(
        default=MAX_ROWS, ge=1, le=MAX_ROWS, description="Services requested (at most 9)."
    )
    time_offset: int = Field(
        default=0, ge=-119, le=119, description="Minutes from now the board starts."
    )
    time_window: int = Field(default=120, ge=1, le=120, description="Minutes the board covers.")
    walk_minutes: int = Field(
        default=0,
        ge=0,
        le=90,
        description="Hide trains leaving sooner than this (your walk to the station).",
    )
    show_operator: bool = Field(default=True, description="Name the train operator.")
    show_details: bool = Field(
        default=True, description="A page with the next train's details and any delay reason."
    )
    show_messages: bool = Field(
        default=True, description="National Rail disruption messages, when there are any."
    )
    notify: bool = Field(
        default=False,
        description="Raise rail.cancelled and rail.delayed events for services on the board.",
    )
    delay_minutes: int = Field(
        default=10, ge=1, le=120, description="With notify: how late counts as delayed."
    )
    refresh_seconds: int = Field(
        default=60, ge=30, le=900, description="Seconds between requests per station."
    )
    page_seconds: int = Field(default=10, ge=3, le=120, description="Seconds per page.")
    base_url: str = Field(
        default=DEFAULT_BASE_URL,
        max_length=300,
        description="Advanced: the product URL from your Rail Data Marketplace subscription "
        "(up to /LDBWS; a full operation URL is trimmed). Public https addresses only.",
    )

    @field_validator("stations", mode="before")
    @classmethod
    def _stations(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.replace(",", " ").split()
        if isinstance(value, list):
            value = [str(v).strip().upper() for v in value if str(v).strip()]
            bad = [v for v in value if not CRS.fullmatch(v)]
            if bad:
                raise ValueError(f"not CRS codes: {', '.join(bad)}")
            return list(dict.fromkeys(value))
        return value

    @field_validator("calling_at")
    @classmethod
    def _calling_at(cls, value: str | None) -> str | None:
        value = (value or "").strip().upper() or None
        if value is not None and not CRS.fullmatch(value):
            raise ValueError("give a three-letter CRS code")
        return value

    @field_validator("base_url")
    @classmethod
    def _base_url(cls, value: str) -> str:
        value = normalise_base_url(value)
        parts = urlsplit(value)
        if parts.scheme != "https" or not parts.hostname:
            raise ValueError("give the https:// address from your RDM subscription")
        return value


@dataclass(frozen=True, slots=True)
class Page:
    station: int
    kind: str
    """``board``, ``detail`` or ``message``."""
    index: int = 0
    """Which service (detail) or message."""


def _key_rejected(error: str | None) -> bool:
    return bool(error) and str(error).startswith(("HTTP 401", "HTTP 403"))


class UkRailApp(AppPlugin[UkRailConfig]):
    manifest = AppManifest(
        id="uk_rail",
        name="UK rail departures",
        description="Live National Rail departure boards: times, platforms, expected times, "
        "calling points and disruption. Needs a free Rail Data Marketplace key (Live "
        "Departure Board product).",
        icon="train",
        icon_art=(
            "#######",
            "#.....#",
            "#.....#",
            "#######",
            "#.#.#.#",
            "#######",
            ".#...#.",
        ),
        category=AppCategory.TRANSPORT,
        version="1.0.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        frame_interval=0.1,
        refresh_interval=15.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd"),
        required_providers=(RailDataBoard.id,),
        attribution="Powered by National Rail Enquiries (Darwin, via the Rail Data Marketplace)",
        attribution_url=ATTRIBUTION_URL,
    )
    Config = UkRailConfig

    def __init__(self, config: UkRailConfig) -> None:
        super().__init__(config)
        self._ctx: AppContext | None = None
        self._subs: list[DataSubscription[StationBoard]] = []
        self._problem: tuple[str, list[str]] | None = None
        self._now: datetime | None = None
        self._notified: set[str] = set()
        self._step = 0
        """Stations stepped by touch or buttons (``on_input``)."""

    async def start(self, ctx: AppContext) -> None:
        c = self.config
        self._ctx = ctx
        self._problem = None
        if not c.stations:
            self._problem = ("SET STATIONS", ["CRS CODES, E.G. KGX", "IN THIS APP'S SETTINGS"])
            return
        key = ctx.secret(SECRET)
        if key is None and not ctx.is_simulated(RailDataBoard.id):
            self._problem = ("NO KEY", ["RDM_LDB_API_KEY", "SETTINGS > CREDENTIALS"])
            return
        self._subs = [
            ctx.subscribe(
                RailDataBoard(
                    crs,
                    api_key=key,
                    base_url=c.base_url,
                    kind=c.board,
                    rows=c.rows,
                    filter_crs=c.calling_at,
                    filter_type=c.filter_type,
                    time_offset=c.time_offset,
                    time_window=c.time_window,
                    refresh=timedelta(seconds=c.refresh_seconds),
                )
            )
            for crs in c.stations
        ]

    async def stop(self) -> None:
        for sub in self._subs:
            sub.close()
        self._subs, self._ctx = [], None

    def health(self) -> HealthStatus:
        if self._problem is not None:
            return HealthStatus.degraded(" ".join([self._problem[0], *self._problem[1]]).lower())
        if any(_key_rejected(sub.status().last_error) for sub in self._subs):
            return HealthStatus.degraded("rdm_ldb_api_key rejected (HTTP 401/403)")
        return HealthStatus.ok()

    # -- data --------------------------------------------------------------------------

    def services(self, board: StationBoard, now: datetime) -> list[Service]:
        """The services worth showing: not yet gone, and catchable after the walk."""
        earliest = now + timedelta(minutes=self.config.walk_minutes)
        out = []
        for s in board.services:
            leaves = departure_time(s, now)
            if leaves is None or leaves >= earliest - timedelta(minutes=1):
                out.append(s)
        return out

    async def update(self, ctx: UpdateContext) -> None:
        self._now = ctx.now
        if not self.config.notify or self._ctx is None:
            return
        current: set[str] = set()
        for sub in self._subs:
            snap = sub.snapshot
            if snap is None or snap.simulated:
                continue
            board = snap.value
            for s in self.services(board, ctx.now):
                problem = disrupted(s, ctx.now, self.config.delay_minutes)
                if problem is None:
                    continue
                key = f"rail:{board.crs}:{s.service_id or s.scheduled}:{problem}"
                current.add(key)
                if key in self._notified:
                    continue
                self._notified.add(key)
                self._emit(board, s, problem, ctx.now)
        self._notified &= current

    def _emit(self, board: StationBoard, s: Service, problem: str, now: datetime) -> None:
        if self._ctx is None:
            return
        where = f"{s.scheduled or ''} {board.name} TO {s.place}".upper()
        if problem == "cancelled":
            title, detail = f"{s.scheduled} {s.place} CANCELLED", s.cancel_reason
        else:
            late = late_minutes(s, now)
            title = f"{s.scheduled} {s.place} " + (f"{late} MIN LATE" if late else "DELAYED")
            detail = s.delay_reason or where
        self._ctx.emit_event(
            f"rail.{problem}",
            title.upper()[:48],
            detail=(detail or where)[:96],
            dedupe_key=f"rail:{board.crs}:{s.service_id or s.scheduled}:{problem}",
        )

    def state(self) -> dict[str, Any]:
        now = self._now
        stations: list[dict[str, Any] | None] = []
        for sub in self._subs:
            snap = sub.snapshot
            if snap is None:
                stations.append(None)
                continue
            board = snap.value
            shown = self.services(board, now) if now else list(board.services)
            stations.append(
                {
                    "crs": board.crs,
                    "name": board.name,
                    "board": board.kind,
                    "filter": board.filter_name,
                    "generated_at": board.generated_at.isoformat(),
                    "messages": list(board.messages),
                    "services": [
                        {
                            **s.model_dump(exclude={"calling_at"}),
                            "expected_display": expected(s)[0],
                            "calling_at": [p.model_dump() for p in s.calling_at],
                        }
                        for s in shown
                    ],
                    "fetched_at": snap.fetched_at.isoformat(),
                    "simulated": snap.simulated,
                }
            )
        return {
            "problem": None if self._problem is None else self._problem[0],
            "stations": stations,
            "walk_minutes": self.config.walk_minutes,
            "attribution": ATTRIBUTION,
        }

    # -- pixels ------------------------------------------------------------------------

    def _pages(self, now: datetime) -> list[Page]:
        pages: list[Page] = []
        for i, sub in enumerate(self._subs):
            pages.append(Page(i, "board"))
            snap = sub.snapshot
            if snap is None:
                continue
            services = self.services(snap.value, now)
            if self.config.show_details and services:
                pages.append(Page(i, "detail", 0))
                worst = next(
                    (n for n, s in enumerate(services) if disrupted(s, now, 1) is not None), None
                )
                if worst not in {None, 0}:
                    pages.append(Page(i, "detail", worst or 0))
            if self.config.show_messages:
                pages += [Page(i, "message", n) for n in range(len(snap.value.messages))]
        return pages

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is RenderProfile.MATRIX:
            self._render_matrix(canvas, ctx)
        else:
            self._render_hires(canvas, ctx)
            apply_burn_in_shift(canvas, ctx)

    def _render_matrix(self, canvas: Canvas, ctx: RenderContext) -> None:
        compact = frame_layout(canvas.width, canvas.height).compact
        if self._problem is not None:
            body = draw_frame(canvas, ctx, title="NATIONAL RAIL", rule=CAUTION)
            message, detail = self._problem
            if compact:
                detail = ["OPEN SETTINGS" if message == "NO KEY" else "APP SETTINGS"]
            draw_notice(canvas, body, message, detail)
            return
        pages = self._pages(ctx.now)
        page = pages[page_index(ctx.now, self.config.page_seconds, len(pages))]
        sub = self._subs[page.station]
        data = Freshness.of(sub, ctx.now)
        crs = self.config.stations[page.station]
        clock = ctx.now.astimezone(UK).strftime("%H:%M")
        if _key_rejected(data.error):
            body = draw_frame(canvas, ctx, title=crs, context=clock, rule=ALERT)
            detail = ["CHECK KEY/URL"] if compact else ["RDM_LDB_API_KEY", "CHECK KEY AND BASE URL"]
            draw_notice(canvas, body, "KEY REJECTED", detail)
            return
        snap = sub.snapshot
        if snap is None:
            body = draw_frame(canvas, ctx, title=crs, context=clock, data=data)
            draw_data_notice(canvas, body, data)
            return
        board = snap.value
        services = self.services(board, ctx.now)
        c = self.config
        if page.kind == "message":
            title = "NOTICE" if compact else f"{board_title(board)} NOTICE"
            body = draw_frame(
                canvas,
                ctx,
                title=title,
                context=clock,
                rule=CAUTION,
                data=data,
                footer="POWERED BY NATIONAL RAIL ENQUIRIES",
            )
            seconds = int(ctx.now.timestamp() % c.page_seconds)
            draw_message(canvas, body, board.messages[page.index], seconds // MESSAGE_PAGE_SECONDS)
            return
        if page.kind == "detail" and page.index < len(services):
            s = services[page.index]
            problem = disrupted(s, ctx.now, 1)
            reason = s.cancel_reason or s.delay_reason
            body = draw_frame(
                canvas,
                ctx,
                title=board.crs if compact else board_title(board),
                context=clock,
                rule=ALERT if problem == "cancelled" else CAUTION if problem else GOOD,
                footer=(reason or footer_calling(s, operator=c.show_operator)).upper(),
                data=data,
            )
            draw_detail(canvas, body, s, operator=c.show_operator, compact=compact)
            return
        title = board.crs if compact else board_title(board)
        if board.kind == "arrivals":
            title = f"{title} ARR"
        body = draw_frame(
            canvas,
            ctx,
            title=title,
            context=clock,
            rule=ACCENT,
            footer=footer_calling(services[0] if services else None, operator=c.show_operator),
            data=data,
        )
        if not services:
            to = f"TO {board.filter_name.upper()}" if board.filter_name else "IN THE NEXT"
            draw_notice(canvas, body, "NO TRAINS", [to, f"{c.time_window} MINUTES"])
            return
        per_page = max(1, body.height // (COMPACT_ROW if compact else ROW))
        sub_page = page_index(ctx.now, max(1, c.page_seconds // 2), -(-len(services) // per_page))
        draw_board(canvas, body, services, compact=compact, page=sub_page)

    # -- other displays ----------------------------------------------------------------

    def _render_hires(self, canvas: Canvas, ctx: RenderContext) -> None:
        """A full station board (``uk_rail_hires``); stations take turns on screens, paper
        shows the first."""
        style = style_for(ctx)
        if self._problem is not None:
            body = draw_page(canvas, ctx, style, title="National Rail")
            draw_page_notice(canvas, style, body, self._problem[0].capitalize(), self._problem[1])
            return
        paper = ctx.profile is RenderProfile.EINK
        count = len(self._subs)
        index = 0
        if not paper and count > 1:
            index = (page_index(ctx.now, self.config.page_seconds * 2, count) + self._step) % count
        sub = self._subs[index]
        data = Freshness.of(sub, ctx.now)
        snap = sub.snapshot
        board = snap.value if snap is not None else None
        kind = "Arrivals" if self.config.board == "arrivals" else "Departures"
        context = kind if paper else f"{kind} · {hires.clock(ctx.now)}"
        body = draw_page(
            canvas,
            ctx,
            style,
            title=hires.page_title(board) if board else self.config.stations[index],
            context=context,
            footer=hires.ATTRIBUTION_LINE,
            data=data,
            updated=snap.fetched_at if snap else None,
        )
        if _key_rejected(data.error):
            draw_page_notice(
                canvas, style, body, "Key rejected", ["Check rdm_ldb_api_key and the base URL"]
            )
        elif board is None:
            draw_page_data_notice(canvas, style, body, data)
        else:
            hires.draw_board(
                canvas, style, body, board, services=self.services(board, ctx.now), now=ctx.now
            )

    def next_change(self, ctx: RenderContext) -> datetime | None:
        """Paper: the next minute (trains leave the board on the minute)."""
        return next_minute(ctx.now) if ctx.profile is RenderProfile.EINK else None

    def on_input(self, event: InputEvent) -> bool:
        """Next and previous step through the stations on touch screens."""
        if event.action in {"next", "previous"} and len(self._subs) > 1:
            self._step += 1 if event.action == "next" else -1
            return True
        return False


PLUGIN = UkRailApp
