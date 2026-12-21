"""TfL: line status for the Tube, DLR, Overground and Elizabeth line, and live arrivals
at your bus stops and stations.

Data from the TfL Unified API (free; works without a key, an optional free
``tfl_app_key`` credential raises the rate limit). Disruptions are listed first with
TfL's own reason scrolling in the footer; lines with good service are collapsed into
one dim row. Stops are NaPTAN ids (see docs/data-sources.md for how to find them).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.apps.native import PROFILES, RotatingPage, paper_time
from pixelhub.apps.tfl_lines import (
    QUIET,
    line_color,
    line_name,
    line_tag,
    severity_color,
    short_status,
)
from pixelhub.providers.tfl import (
    ATTRIBUTION,
    ATTRIBUTION_URL,
    SEVERITY_ORDER,
    Arrival,
    Line,
    LineStatus,
    StopArrivals,
    TflArrivals,
    TflLineStatus,
)
from pixelhub.sdk import (
    RGB,
    Align,
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    DataSubscription,
    Freshness,
    Rect,
    RenderContext,
    RenderProfile,
    UpdateContext,
    draw_data_notice,
    draw_frame,
    draw_notice,
    frame_layout,
    load_font,
)
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
)
from pixelhub.sdk.panels import stack
from pixelhub.sdk.screen import ACCENT, ALERT, BAND, CAUTION, GOOD, LABEL, TEXT, fit_text
from pixelhub.sdk.widgets import MISSING, draw_page_dots, page_index

SECRET_APP_KEY = "tfl_app_key"  # noqa: S105 - a credential's name, not its value
STOP_ID = re.compile(r"^[0-9A-Z]{4,20}$")
LINE_ID = re.compile(r"^[a-z0-9-]{2,30}$")
MAX_STOPS = 6
DUE_SECONDS = 60
"""TfL's own countdown shows "due" for the last minute."""
GONE_SECONDS = -30
ROW, COMPACT_ROW = 9, 8
STOP_SUFFIXES = (
    " Underground Station",
    " DLR Station",
    " Rail Station",
    " (London) Rail Station",
    " Station",
)


class Mode(StrEnum):
    TUBE = "tube"
    DLR = "dlr"
    OVERGROUND = "overground"
    ELIZABETH = "elizabeth-line"
    TRAM = "tram"


class TflConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    show_status: bool = Field(default=True, description="The line status board.")
    modes: set[Mode] = Field(
        default={Mode.TUBE, Mode.DLR, Mode.OVERGROUND, Mode.ELIZABETH},
        min_length=1,
        description="Which networks the status board covers.",
    )
    favourite_lines: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Line ids listed first and watched for disruption, e.g. victoria, "
        "elizabeth, northern, dlr, windrush.",
    )
    stops: list[str] = Field(
        default_factory=list,
        max_length=MAX_STOPS,
        description="Stops and stations for live arrivals, as TfL StopPoint (NaPTAN) ids, "
        "e.g. 490014585N (a bus stop) or 940GZZLUOXC (Oxford Circus). See the TfL section "
        "of docs/data-sources.md for how to find them.",
    )
    notify: bool = Field(
        default=False,
        description="Raise a tfl.disruption event when a favourite line leaves good service.",
    )
    page_seconds: int = Field(default=8, ge=3, le=120, description="Seconds per page.")

    @field_validator("favourite_lines", mode="before")
    @classmethod
    def _lines(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.replace(",", " ").split()
        if isinstance(value, list):
            value = [str(v).strip().lower() for v in value if str(v).strip()]
            bad = [v for v in value if not LINE_ID.fullmatch(v)]
            if bad:
                raise ValueError(f"not TfL line ids: {', '.join(bad)}")
            return list(dict.fromkeys(value))
        return value

    @field_validator("stops", mode="before")
    @classmethod
    def _stops(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.replace(",", " ").split()
        if isinstance(value, list):
            value = [str(v).strip().upper() for v in value if str(v).strip()]
            bad = [v for v in value if not STOP_ID.fullmatch(v)]
            if bad:
                raise ValueError(f"not StopPoint ids: {', '.join(bad)}")
            return list(dict.fromkeys(value))
        return value


@dataclass(frozen=True, slots=True)
class StatusRow:
    line: Line | None
    """None: a summary row (``count`` lines with good service, or closed overnight)."""
    count: int = 0
    closed: bool = False


@dataclass(frozen=True, slots=True)
class Page:
    kind: str
    """``status`` or ``arrivals``."""
    index: int
    """Stop index for arrivals."""
    sub: int
    of: int


def _rank(line: Line) -> int:
    worst = line.worst
    return SEVERITY_ORDER.get(worst.severity, 15) if worst else 99


def disrupted(line: Line) -> bool:
    """Not good service, and not just the normal overnight closure."""
    worst = line.worst
    return not line.good and worst is not None and worst.severity not in QUIET


def status_rows(status: LineStatus, favourites: list[str]) -> list[StatusRow]:
    """Disruptions first (worst first, favourites first among equals), then the other
    favourite lines, then one row for lines closed overnight and one for good service."""
    fav = {line_id: i for i, line_id in enumerate(favourites)}
    problems = [line for line in status.lines if disrupted(line)]
    problems.sort(key=lambda line: (_rank(line), fav.get(line.id, 99), line.name))
    calm = [line for line in status.lines if not disrupted(line)]
    pinned = sorted((line for line in calm if line.id in fav), key=lambda line: fav[line.id])
    rows = [StatusRow(line) for line in [*problems, *pinned]]
    rest = [line for line in calm if line.id not in fav]
    closed = sum(1 for line in rest if not line.good)
    if closed:
        rows.append(StatusRow(None, closed, closed=True))
    if len(rest) > closed:
        rows.append(StatusRow(None, len(rest) - closed))
    return rows


def stop_title(name: str | None, stop_id: str) -> str:
    if not name:
        return stop_id
    for suffix in STOP_SUFFIXES:
        if name.endswith(suffix):
            return name[: -len(suffix)].upper()
    return name.upper()


def minutes_text(arrival: Arrival, now: datetime) -> str:
    seconds = (arrival.expected - now).total_seconds()
    return "DUE" if seconds < DUE_SECONDS else f"{int(seconds // 60)}M"


def live_arrivals(stop: StopArrivals, now: datetime) -> list[Arrival]:
    return [a for a in stop.arrivals if (a.expected - now).total_seconds() > GONE_SECONDS]


class TflApp(RotatingPage[TflConfig]):
    manifest = AppManifest(
        profiles=PROFILES,
        id="tfl",
        name="TfL status and arrivals",
        description="London: Tube, DLR, Overground and Elizabeth line status with reasons, "
        "and live arrivals at your bus stops and stations. Free, no key needed.",
        icon="train",
        icon_art=(
            ".#####.",
            "#.....#",
            "#######",
            "#.....#",
            "#.#.#.#",
            ".#####.",
            "#.....#",
        ),
        category=AppCategory.TRANSPORT,
        version="1.0.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        frame_interval=0.1,
        refresh_interval=15.0,
        required_providers=(TflLineStatus.id, TflArrivals.id),
        attribution=ATTRIBUTION,
        attribution_url=ATTRIBUTION_URL,
    )
    Config = TflConfig

    def __init__(self, config: TflConfig) -> None:
        super().__init__(config)
        self._ctx: AppContext | None = None
        self._status: DataSubscription[LineStatus] | None = None
        self._stops: list[DataSubscription[StopArrivals]] = []
        self._now: datetime | None = None
        self._alerted: dict[str, int] = {}

    async def start(self, ctx: AppContext) -> None:
        self._ctx = ctx
        key = ctx.secret(SECRET_APP_KEY)
        c = self.config
        if c.show_status:
            modes = sorted(m.value for m in c.modes)
            self._status = ctx.subscribe(TflLineStatus(modes, app_key=key))
        self._stops = [ctx.subscribe(TflArrivals(s, app_key=key)) for s in c.stops]

    async def stop(self) -> None:
        for sub in [self._status, *self._stops]:
            if sub is not None:
                sub.close()
        self._status, self._stops, self._ctx = None, [], None

    # -- data and events ---------------------------------------------------------------

    async def update(self, ctx: UpdateContext) -> None:
        self._now = ctx.now
        snapshot = self._status.snapshot if self._status is not None else None
        if snapshot is None or snapshot.simulated or not self.config.notify:
            return
        for line in snapshot.value.lines:
            if line.id not in self.config.favourite_lines:
                continue
            worst = line.worst
            if worst is None or line.good or worst.severity in QUIET:
                self._alerted.pop(line.id, None)
                continue
            if self._alerted.get(line.id) == worst.severity or self._ctx is None:
                continue
            self._alerted[line.id] = worst.severity
            self._ctx.emit_event(
                "tfl.disruption",
                f"{line_name(line.id, line.name)} {worst.description.upper()}"[:48],
                detail=(worst.reason or "")[:96] or None,
                dedupe_key=f"tfl:{line.id}:{worst.severity}",
            )

    def state(self) -> dict[str, Any]:
        status = self._status.snapshot if self._status is not None else None
        now = self._now
        return {
            "status": None
            if status is None
            else {
                "lines": [
                    {
                        "id": line.id,
                        "name": line.name,
                        "mode": line.mode,
                        "color": "#{:02x}{:02x}{:02x}".format(*line_color(line.id, line.mode)),
                        "good": line.good,
                        "statuses": [s.model_dump() for s in line.statuses],
                    }
                    for line in status.value.lines
                ],
                "fetched_at": status.fetched_at.isoformat(),
                "simulated": status.simulated,
            },
            "stops": [
                None
                if sub.snapshot is None
                else {
                    "id": sub.snapshot.value.stop_id,
                    "name": sub.snapshot.value.stop_name,
                    "arrivals": [
                        {
                            "line": a.line,
                            "mode": a.mode,
                            "destination": a.destination,
                            "platform": a.platform,
                            "expected": a.expected.isoformat(),
                        }
                        for a in (live_arrivals(sub.snapshot.value, now) if now else [])
                    ],
                    "fetched_at": sub.snapshot.fetched_at.isoformat(),
                    "simulated": sub.snapshot.simulated,
                }
                for sub in self._stops
            ],
            "favourite_lines": self.config.favourite_lines,
            "attribution": ATTRIBUTION,
        }

    # -- pixels ------------------------------------------------------------------------

    def _pages(self, now: datetime, per_page: int) -> list[Page]:
        pages: list[Page] = []
        if self._status is not None:
            snap = self._status.snapshot
            count = len(status_rows(snap.value, self.config.favourite_lines)) if snap else 0
            subs = max(1, -(-count // per_page))
            pages += [Page("status", 0, i, subs) for i in range(subs)]
        for i, sub in enumerate(self._stops):
            stop = sub.snapshot
            count = len(live_arrivals(stop.value, now)) if stop else 0
            subs = min(3, max(1, -(-count // per_page)))
            pages += [Page("arrivals", i, j, subs) for j in range(subs)]
        return pages

    def _native(self, canvas: Canvas, ctx: RenderContext) -> None:
        style = style_for(ctx)
        m = Metrics.of(canvas.width, canvas.height)
        capacity = max(1, (canvas.height - 6 * m.em) // (m.em * (5 if m.tall else 2)))
        pages = self._pages(ctx.now, capacity)
        if not pages:
            body = draw_page(canvas, ctx, style, title="Transport for London")
            draw_page_notice(
                canvas, style, body, "No routes", ["Turn on line status or add a stop"]
            )
            return
        page = pages[self.page(ctx, self.config.page_seconds, len(pages))]
        first = page.sub * capacity
        rows: list[tuple[str, str, RGB, RGB]] = []
        if page.kind == "status":
            data = Freshness.of(self._status, ctx.now)
            snap = self._status.snapshot if self._status else None
            title = "TfL line status"
            updated = snap.fetched_at if snap else None
            entries = status_rows(snap.value, self.config.favourite_lines) if snap else []
            for item in entries[first : first + capacity]:
                if item.line is None:
                    text = "Closed overnight" if item.closed else "Good service"
                    color = style.muted if item.closed else style.good
                    rows.append((f"{item.count} lines", text, color, color))
                    continue
                line = item.line
                desc = line.worst.description if line.worst else "--"
                signal = style.signal(severity_color(_worst(line)))
                rows.append((line.name, desc, style.signal(line_color(line.id, line.mode)), signal))
        else:
            sub = self._stops[page.index]
            data = Freshness.of(sub, ctx.now)
            stop = sub.snapshot
            title = (stop.value.stop_name if stop else None) or self.config.stops[page.index]
            updated = stop.fetched_at if stop else None
            arrivals = live_arrivals(stop.value, ctx.now) if stop else []
            for a in arrivals[first : first + capacity]:
                tag = line_tag(a.line_id, a.line, a.mode)
                minutes = minutes_text(a, ctx.now)
                rows.append(
                    (
                        f"{tag}  {a.destination or MISSING}",
                        minutes,
                        style.signal(line_color(a.line_id, a.mode)),
                        style.good if minutes == "DUE" else style.text,
                    )
                )
        context = "Arrivals" if page.kind == "arrivals" else ""
        if page.of > 1:
            context = f"{context}  {page.sub + 1} / {page.of}".strip()
        body = draw_page(
            canvas,
            ctx,
            style,
            title=title,
            context=context,
            footer="" if m.tall else "Powered by TfL Open Data",
            data=data,
            updated=updated,
        )
        if m.tall:
            body, source = stack(body, [1.0, m.em], gap=m.gap)
            draw_fitted(
                canvas,
                style,
                source.x,
                source.bottom,
                "Powered by TfL Open Data",
                size=m.label_for(style),
                width=source.width,
                color=style.muted,
            )
        if draw_page_data_notice(canvas, style, body, data):
            return
        if not rows:
            draw_page_notice(
                canvas,
                style,
                body,
                "No arrivals predicted" if page.kind == "arrivals" else "No line information",
            )
            return
        self._native_rows(canvas, style, body, rows, arrivals=page.kind == "arrivals")

    @staticmethod
    def _native_rows(
        canvas: Canvas,
        style: Style,
        body: Rect,
        rows: list[tuple[str, str, RGB, RGB]],
        *,
        arrivals: bool,
    ) -> None:
        m = Metrics.of(canvas.width, canvas.height)
        gap = m.gap // 2
        for i, (box, row) in enumerate(
            zip(stack(body, [1.0] * len(rows), gap=gap), rows, strict=True)
        ):
            label, text, swatch, tone = row
            if style.eink and i:
                canvas.hline(box.x, box.y - gap // 2, box.width, style.border)
            if not style.eink:
                canvas.rect(box.x, box.y, box.width, box.height, style.panel, filled=True)
                canvas.rect(box.x, box.y, max(3, m.em // 4), box.height, swatch, filled=True)
            inner = box.inset(m.gap)
            split = [1.0, 1.0] if m.tall or not arrivals else [4.0, 1.0]
            left, right = stack(inner, split, vertical=m.tall, gap=gap)
            size = min(left.height * 2 // 3, 2 * m.em)
            draw_fitted(
                canvas,
                style,
                left.x,
                left.y + (left.height + cap(size)) // 2,
                label,
                width=left.width,
                size=size,
                weight="semibold",
            )
            draw_fitted(
                canvas,
                style,
                right.right,
                right.y + (right.height + cap(size)) // 2,
                text,
                width=right.width,
                size=size,
                align=Align.RIGHT,
                color=tone,
                weight="semibold",
            )

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is not RenderProfile.MATRIX:
            self._native(canvas, paper_time(ctx))
            apply_burn_in_shift(canvas, ctx)
            return
        compact = frame_layout(canvas.width, canvas.height).compact
        height = COMPACT_ROW if compact else ROW
        per_page = max(1, frame_layout(canvas.width, canvas.height).body.height // height)
        pages = self._pages(ctx.now, per_page)
        if not pages:
            body = draw_frame(canvas, ctx, title="TFL", rule=CAUTION)
            draw_notice(canvas, body, "NOTHING TO SHOW", ["TURN ON STATUS OR", "ADD STOPS"])
            return
        page = pages[page_index(ctx.now, self.config.page_seconds, len(pages))]
        if page.kind == "status":
            self._draw_status(canvas, ctx, page, height, compact=compact)
        else:
            self._draw_arrivals(canvas, ctx, page, height, compact=compact)

    def _draw_status(
        self, canvas: Canvas, ctx: RenderContext, page: Page, height: int, *, compact: bool
    ) -> None:
        data = Freshness.of(self._status, ctx.now)
        snap = self._status.snapshot if self._status is not None else None
        rows = status_rows(snap.value, self.config.favourite_lines) if snap else []
        per_page = max(1, frame_layout(canvas.width, canvas.height).body.height // height)
        shown = rows[page.sub * per_page : (page.sub + 1) * per_page]
        problems = [r.line for r in rows if r.line is not None and disrupted(r.line)]
        severe = any(severity_color(_worst(line)) == ALERT for line in problems)
        reasons = [
            r.line.worst.reason for r in shown if r.line and r.line.worst and r.line.worst.reason
        ]
        footer = "  +++  ".join(reasons) if reasons else "POWERED BY TFL OPEN DATA"
        context = f"{page.sub + 1}/{page.of}" if page.of > 1 else ""
        if not compact and problems:
            context = f"{len(problems)} DISRUPTED {context}".strip()
        body = draw_frame(
            canvas,
            ctx,
            title="TFL STATUS",
            context=context,
            rule=(ALERT if severe else CAUTION) if problems else GOOD,
            footer=footer.upper(),
            data=data,
        )
        if snap is None:
            draw_data_notice(canvas, body, data)
            return
        if all(line.good for line in snap.value.lines):
            draw_notice(canvas, body, "GOOD SERVICE", ["ON ALL LINES"], color=GOOD)
            return
        width = body.width - (3 if page.of > 1 else 0)
        for i, row in enumerate(shown):
            y = body.y + i * height
            if i % 2 == 1:
                canvas.rect(body.x, y, width, height, BAND, filled=True)
            self._status_row(canvas, Rect(body.x, y, width, height), row, compact=compact)
        if page.of > 1:
            draw_page_dots(canvas, body.right - 1, body.y, page.of, page.sub)

    @staticmethod
    def _status_row(canvas: Canvas, rect: Rect, row: StatusRow, *, compact: bool) -> None:
        font = load_font("4x6")
        ty = rect.y + (rect.height - font.line_height + 1) // 2
        text_x = rect.x + (3 if compact else 5)
        if row.line is None:
            others = "OTHER LINES" if row.count > 1 else "OTHER LINE"
            text = f"+{row.count}" if compact else f"{row.count} {others}"
            canvas.text(text_x, ty, text, font, LABEL)
            if row.closed:
                status, color = ("CLOSED" if compact else "SERVICE CLOSED"), LABEL
            else:
                status, color = ("GOOD" if compact else "GOOD SERVICE"), GOOD
            canvas.text(rect.right, ty, status, font, color, align=Align.RIGHT)
            return
        line = row.line
        worst = line.worst
        bar = 2 if compact else 3
        canvas.rect(
            rect.x, rect.y + 1, bar, rect.height - 2, line_color(line.id, line.mode), filled=True
        )
        if worst is None:
            status, color = MISSING, LABEL
        else:
            status = short_status(worst.description) if compact else worst.description.upper()
            color = severity_color(worst.severity)
        status_w = font.text_width(status)
        name = line_tag(line.id, line.name, line.mode) if compact else line_name(line.id, line.name)
        name_color = LABEL if line.good else TEXT
        canvas.text(
            text_x, ty, fit_text(name, font, rect.right - text_x - status_w - 1), font, name_color
        )
        canvas.text(rect.right, ty, status, font, color, align=Align.RIGHT)

    def _draw_arrivals(
        self, canvas: Canvas, ctx: RenderContext, page: Page, height: int, *, compact: bool
    ) -> None:
        sub = self._stops[page.index]
        data = Freshness.of(sub, ctx.now)
        snap = sub.snapshot
        stop_id = self.config.stops[page.index]
        title = stop_title(snap.value.stop_name if snap else None, stop_id)
        context = "" if compact else (f"{page.sub + 1}/{page.of}" if page.of > 1 else "MIN")
        header = load_font("4x6")
        room = canvas.width - 4 - header.text_width(context) - (6 if context else 0)
        title = fit_text(title, header, room)
        body = draw_frame(
            canvas,
            ctx,
            title=title,
            context=context,
            rule=ACCENT,
            footer="POWERED BY TFL OPEN DATA",
            data=data,
        )
        if snap is None:
            draw_data_notice(canvas, body, data)
            return
        arrivals = live_arrivals(snap.value, ctx.now)
        if not arrivals:
            draw_notice(canvas, body, "NO ARRIVALS", ["PREDICTED RIGHT NOW"])
            return
        per_page = max(1, body.height // height)
        shown = arrivals[page.sub * per_page : (page.sub + 1) * per_page]
        font = load_font("4x6")
        width = body.width - (3 if page.of > 1 else 0)
        dest_x = body.x + 22  # a 2-px bar, a four-character route or line tag, a gap
        for i, a in enumerate(shown):
            y = body.y + i * height
            ty = y + (height - font.line_height + 1) // 2
            if i % 2 == 1:
                canvas.rect(body.x, y, width, height, BAND, filled=True)
            color = line_color(a.line_id, a.mode)
            x = body.x
            if a.mode != "bus":
                canvas.rect(x, y + 1, 2, height - 2, color, filled=True)
            tag = line_tag(a.line_id, a.line, a.mode)
            canvas.text(x + 3, ty, tag, font, TEXT if a.mode == "bus" else color)
            minutes = minutes_text(a, ctx.now)
            canvas.text(
                body.x + width,
                ty,
                minutes,
                font,
                GOOD if minutes == "DUE" else TEXT,
                align=Align.RIGHT,
            )
            room = body.x + width - dest_x - font.text_width("00M") - 3
            dest = (a.destination or MISSING).upper()
            for suffix in (" UNDERGROUND STATION", " DLR STATION", " RAIL STATION"):
                dest = dest.removesuffix(suffix)
            canvas.text(
                dest_x,
                ty,
                fit_text(dest, font, room),
                font,
                TEXT if a.destination else LABEL,
            )
        if page.of > 1:
            draw_page_dots(canvas, body.right - 1, body.y, page.of, page.sub)


def _worst(line: Line) -> int:
    worst = line.worst
    return worst.severity if worst else 0


PLUGIN = TflApp
