"""What the mesh apps share: the view, the events, ``state()`` and rendering.

Subclasses (Meshtastic, MeshCore) provide the manifest, the config and
``_subscribe`` (which data source to listen to).
"""

from __future__ import annotations

import logging
from abc import abstractmethod
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Generic, Literal, TypeVar

from pydantic import BaseModel

from pixelhub.apps import mesh_screens, radio_hires
from pixelhub.apps.mesh_screens import MeshOptions, MeshView, battery_text, build_view
from pixelhub.apps.radio_common import GLYPH_COLORS, age_text, distance_text
from pixelhub.apps.radio_hires import MapPoint, PageMessage, RadioPage
from pixelhub.render import Align
from pixelhub.sdk import AppPlugin, Freshness, RenderProfile, draw_frame, draw_notice
from pixelhub.sdk.hires import style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
    next_minute,
)
from pixelhub.sdk.panels import HCell, HCol
from pixelhub.sdk.screen import CAUTION
from pixelhub.sdk.widgets import page_index

if TYPE_CHECKING:
    from pixelhub.providers.mesh import MeshState
    from pixelhub.render import Canvas
    from pixelhub.sdk import (
        AppContext,
        DataSubscription,
        Location,
        RenderContext,
        TopicLink,
        UpdateContext,
    )
    from pixelhub.sdk.events import PriorityName
    from pixelhub.sdk.panels import Cell

log = logging.getLogger(__name__)
ConfigT = TypeVar("ConfigT", bound=BaseModel)
MAX_KNOWN = 1000


def topic_link(ctx: AppContext) -> TopicLink | None:
    """The shared MQTT connection, or None where PixelHub has none (tests, ``render``)."""
    try:
        return ctx.topic_link()
    except RuntimeError:
        return None


class MeshApp(AppPlugin[ConfigT], Generic[ConfigT]):
    title = "MESH"
    hires_title = "Mesh"
    source_words = "Mesh"

    def __init__(self, config: ConfigT) -> None:
        super().__init__(config)
        self._sub: DataSubscription[MeshState] | None = None
        self._ctx: AppContext | None = None
        self._home: Location | None = None
        self._units: Literal["metric", "imperial"] = "metric"
        self._problem: str | None = None
        self._seen_seq: int | None = None
        self._known: set[str] = set()
        self._lost: set[str] = set()
        self._low: set[str] = set()

    # -- what subclasses provide -----------------------------------------------------------

    @abstractmethod
    def options(self) -> MeshOptions: ...

    @abstractmethod
    def _subscribe(self, ctx: AppContext) -> DataSubscription[MeshState] | str:
        """The subscription, or a problem to show (``SET UP MQTT``)."""

    def _screens(self) -> list[str]:
        return list(getattr(self.config, "screens", ["nodes"]))

    def _message_matches(self, text: str | None, channel: str, *, direct: bool) -> bool:
        del text, channel, direct
        return True

    def _lost_minutes(self) -> int:
        return int(getattr(self.config, "lost_minutes", 120))

    # -- lifecycle ------------------------------------------------------------------------

    async def start(self, ctx: AppContext) -> None:
        self._ctx = ctx
        self._home = ctx.preferences.location
        self._units = ctx.preferences.units
        self._seen_seq = None
        result = self._subscribe(ctx)
        if isinstance(result, str):
            self._problem, self._sub = result, None
        else:
            self._problem, self._sub = None, result

    async def stop(self) -> None:
        if self._sub is not None:
            self._sub.close()
            self._sub = None
        self._ctx = None

    def _value(self) -> MeshState | None:
        snapshot = self._sub.snapshot if self._sub is not None else None
        return snapshot.value if snapshot is not None else None

    def view(self, now: datetime, home: Location | None = None) -> MeshView | None:
        state = self._value()
        if state is None:
            return None
        return build_view(state, self.options(), home or self._home, now, self._units)

    # -- events ---------------------------------------------------------------------------

    async def update(self, ctx: UpdateContext) -> None:
        if self._sub and self._sub.snapshot and self._sub.snapshot.simulated:
            return
        state = self._value()
        if state is None or self._ctx is None:
            return
        options = self.options()
        first = self._seen_seq is None
        if not first:
            self._message_events(state, options)
        self._seen_seq = max((m.seq for m in state.messages), default=0)
        lost_after = timedelta(minutes=self._lost_minutes())
        for node in state.nodes:
            if not first and node.id not in self._known:
                self._emit(
                    "mesh.node_new",
                    f"New node {node.label}",
                    detail=node.long_name,
                    priority="low",
                    dedupe_key=f"{self.manifest.id}:new:{node.id}",
                )
            self._known.add(node.id)
            if not mesh_screens.is_favourite(node, options.favourites):
                continue
            if ctx.now - node.last_heard >= lost_after:
                if node.id not in self._lost:
                    self._lost.add(node.id)
                    self._emit(
                        "mesh.node_lost",
                        f"{node.label} not heard",
                        detail=f"Last heard {age_text(node.last_heard, ctx.now)} ago",
                        priority="normal",
                        dedupe_key=f"{self.manifest.id}:lost:{node.id}",
                    )
            else:
                self._lost.discard(node.id)
            low = (
                node.battery is not None
                and not node.powered
                and node.battery <= options.battery_low
            )
            if low and node.id not in self._low:
                self._low.add(node.id)
                self._emit(
                    "mesh.battery_low",
                    f"{node.label} battery {battery_text(node)}",
                    detail=node.long_name,
                    priority="normal",
                    dedupe_key=f"{self.manifest.id}:battery:{node.id}",
                )
            elif not low:
                self._low.discard(node.id)
        if len(self._known) > MAX_KNOWN:
            self._known = {n.id for n in state.nodes}

    def _message_events(self, state: MeshState, options: MeshOptions) -> None:
        names = {n.id: n.label for n in state.nodes}
        for m in reversed(state.messages):
            if m.seq <= (self._seen_seq or 0):
                continue
            if not self._message_matches(m.text, m.channel, direct=m.direct):
                continue
            visible = options.show_direct_text if m.direct else options.show_channel_text
            where = "DM" if m.direct else m.channel
            self._emit(
                "mesh.message",
                f"{names.get(m.sender, m.sender)} on {where}",
                detail=(m.text[:96] if visible and m.text else None),
                priority="high" if m.direct else "normal",
                dedupe_key=f"{self.manifest.id}:msg:{m.seq}:{m.sender}",
            )

    def _emit(
        self,
        kind: str,
        title: str,
        *,
        detail: str | None,
        priority: PriorityName,
        dedupe_key: str,
    ) -> None:
        if self._ctx is None:
            return
        try:
            self._ctx.emit_event(
                kind, title[:48], detail=detail, priority=priority, dedupe_key=dedupe_key
            )
        except ValueError:
            log.warning("%s event %s was not valid", self.manifest.id, kind)

    # -- state ----------------------------------------------------------------------------

    def state(self) -> dict[str, Any]:
        snapshot = self._sub.snapshot if self._sub is not None else None
        options = self.options()
        base: dict[str, Any] = {
            "problem": self._problem,
            "attribution": self.manifest.attribution,
            "simulated": bool(snapshot and snapshot.simulated),
            "fetched_at": snapshot.fetched_at.isoformat() if snapshot else None,
            "receive_only": True,
            "privacy": {
                "channel_text": options.show_channel_text,
                "direct_text": options.show_direct_text,
            },
        }
        if snapshot is None:
            return {**base, "nodes": [], "messages": []}
        view = build_view(snapshot.value, options, self._home, snapshot.fetched_at, "metric")
        return {**base, **mesh_screens.view_json(view, snapshot.fetched_at)}

    # -- rendering ------------------------------------------------------------------------

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is not RenderProfile.MATRIX:
            self._render_hires(canvas, ctx)
            apply_burn_in_shift(canvas, ctx)
            return
        options = self.options()
        if self._problem is not None:
            body = draw_frame(canvas, ctx, title=options.name, rule=CAUTION)
            draw_notice(canvas, body, self._problem, ["IN THE WEB UI"], color=CAUTION)
            return
        data = Freshness.of(self._sub, ctx.now)
        screens = self._screens()
        screen = screens[page_index(ctx.now, options.page_seconds * 2, len(screens))]
        state = self._value()
        view = None
        if state is not None:
            view = build_view(
                state, options, ctx.preferences.location, ctx.now, ctx.preferences.units
            )
        mesh_screens.draw(canvas, ctx, screen=screen, view=view, data=data, options=options)

    def _render_hires(self, canvas: Canvas, ctx: RenderContext) -> None:
        style = style_for(ctx)
        data = Freshness.of(self._sub, ctx.now)
        snapshot = self._sub.snapshot if self._sub is not None else None
        body = draw_page(
            canvas,
            ctx,
            style,
            title=self.hires_title,
            context=self.source_words,
            footer="Receive only · " + self.source_words,
            data=data,
            updated=snapshot.fetched_at if snapshot else None,
        )
        if self._problem is not None:
            draw_page_notice(
                canvas, style, body, self._problem.capitalize(), ["Settings in the web UI"]
            )
            return
        if snapshot is None:
            draw_page_data_notice(canvas, style, body, data)
            return
        view = build_view(
            snapshot.value, self.options(), ctx.preferences.location, ctx.now, ctx.preferences.units
        )
        radio_hires.draw(canvas, style, body, hires_page(view, ctx.now))

    def next_change(self, ctx: RenderContext) -> datetime | None:
        return next_minute(ctx.now) if ctx.profile is RenderProfile.EINK else None


def hires_page(view: MeshView, now: datetime) -> RadioPage:
    unit = "km" if view.units == "metric" else "mi"
    rows: list[tuple[Cell, ...]] = []
    for row in view.nodes[:14]:
        n = row.node
        rows.append(
            (
                HCell(n.label, "strong" if row.favourite else "normal"),
                age_text(n.last_heard, now).lower(),
                None if n.snr is None else f"{n.snr:.1f}",
                "direct" if n.hops == 0 else mesh_screens.hops_text(n).lower(),
                battery_text(n).replace("PWR", "mains"),
                distance_text(row.fix.km if row.fix else None, view.units),
            )
        )
    points = tuple(
        MapPoint(r.fix, r.node.label, GLYPH_COLORS[r.glyph], strong=r.favourite)
        for r in view.nodes[:40]
        if r.fix is not None
    )
    messages = tuple(
        PageMessage(
            f"{m.sender} → {m.target} · {age_text(m.at, now).lower()}", m.text, strong=m.highlight
        )
        for m in view.messages[:4]
    )
    return RadioPage(
        table_title=f"Nodes heard · {len(view.nodes)} · {view.online} online",
        columns=(
            HCol(1.0, title="Node"),
            HCol(0.6, Align.RIGHT, "Heard"),
            HCol(0.55, Align.RIGHT, "SNR"),
            HCol(0.7, Align.CENTER, "Hops"),
            HCol(0.6, Align.RIGHT, "Batt"),
            HCol(0.6, Align.RIGHT, unit),
        ),
        rows=tuple(rows),
        empty_table="No nodes heard yet",
        map_title="Around home",
        points=points,
        range_km=view.range_km,
        ring_labels=(
            f"{distance_text(view.range_km / 2, view.units)} {unit}",
            f"{distance_text(view.range_km, view.units)} {unit}",
        ),
        has_home=view.has_home,
        messages_title="Latest messages",
        messages=messages,
        empty_messages="No messages",
    )
