/**
 * The editor's canvas: the dashboard drawn at a real screen's resolution with live data,
 * scaled to fit, with a handle layer on the same CSS grid for moving and resizing.
 */

import { useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";
import { clockParts, hourText } from "../../dashboard/adapters";
import { editLayout, findPage, placeWidget } from "../../dashboard/edit";
import { gridArea, NARROW_PX, pageLayout } from "../../dashboard/grid";
import type { DashboardBody, Orientation, Rect } from "../../dashboard/model";
import { PageGrid } from "../../dashboard/runtime/PageGrid";
import type { Screen } from "../../dashboard/screens";
import type { StreamSnapshot } from "../../dashboard/stream";
import { widgetSpec } from "../../dashboard/widgets/catalogue";
import { WidgetEnvContext, type WidgetEnv } from "../../dashboard/widgets/context";
import { useSize } from "../../dashboard/widgets/useSize";
import { useNow } from "../../hooks/useNow";

interface Drag {
  readonly id: string;
  readonly mode: "move" | "resize";
  readonly pointer: number;
  readonly startX: number;
  readonly startY: number;
  readonly origin: Rect;
  readonly pitchX: number;
  readonly pitchY: number;
  readonly moved: boolean;
  readonly preview: DashboardBody | null;
  readonly ghost: Rect;
}

export interface EditorCanvasProps {
  readonly body: DashboardBody;
  readonly pageId: string;
  readonly orientation: Orientation;
  readonly screen: Screen;
  readonly snapshot: StreamSnapshot;
  readonly env: WidgetEnv;
  readonly selection: ReadonlySet<string>;
  readonly onSelect: (ids: string[], additive: boolean) => void;
  readonly onCommit: (body: DashboardBody, label: string) => void;
  readonly maxHeight: number;
}

function describe(rect: Rect): string {
  return `column ${rect.x + 1}, row ${rect.y + 1}, ${rect.w} by ${rect.h}`;
}

export function EditorCanvas({ body, pageId, orientation, screen, snapshot, env, selection, onSelect, onCommit, maxHeight }: EditorCanvasProps) {
  const [box, available] = useSize();
  const [drag, setDrag] = useState<Drag | null>(null);
  const dragRef = useRef<Drag | null>(null);
  const now = useNow(10_000);
  const shown = drag?.preview ?? body;
  const page = findPage(shown, pageId);
  const scale = available.width > 0 ? Math.min(1, available.width / screen.width, maxHeight / screen.height) : 0;

  const update = (next: Drag | null) => {
    dragRef.current = next;
    setDrag(next);
  };

  if (!page) return null;
  const narrow = screen.width < NARROW_PX;
  const layout = pageLayout(page, orientation, narrow);
  const editRects = editLayout(page, orientation, narrow);

  const begin = (event: ReactPointerEvent<HTMLElement>, id: string, mode: Drag["mode"]) => {
    if (event.button !== 0) return;
    event.stopPropagation();
    const grid = event.currentTarget.closest(".dash-grid");
    const origin = editRects.get(id);
    if (!grid || !origin) return;
    const rect = grid.getBoundingClientRect();
    event.currentTarget.setPointerCapture(event.pointerId);
    if (!selection.has(id) || event.shiftKey) onSelect([id], event.shiftKey);
    update({
      id,
      mode,
      pointer: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      origin,
      pitchX: rect.width / layout.columns,
      pitchY: rect.height / layout.rows,
      moved: false,
      preview: null,
      ghost: origin,
    });
  };

  const move = (event: ReactPointerEvent<HTMLElement>) => {
    const current = dragRef.current;
    if (!current || current.pointer !== event.pointerId) return;
    const dx = Math.round((event.clientX - current.startX) / current.pitchX);
    const dy = Math.round((event.clientY - current.startY) / current.pitchY);
    if (!current.moved && dx === 0 && dy === 0) return;
    const o = current.origin;
    const spec = widgetSpec(page.widgets.find((w) => w.id === current.id)?.type ?? "");
    const minW = Math.min(spec?.min.w ?? 1, layout.columns);
    const minH = spec?.min.h ?? 1;
    const target =
      current.mode === "move"
        ? { ...o, x: o.x + dx, y: o.y + dy }
        : { ...o, w: Math.max(minW, Math.min(layout.columns - o.x, o.w + dx)), h: Math.max(minH, o.h + dy) };
    if (target.x === current.ghost.x && target.y === current.ghost.y && target.w === current.ghost.w && target.h === current.ghost.h && current.moved) return;
    const preview = placeWidget(body, pageId, current.id, target, orientation, narrow);
    update({ ...current, moved: true, ghost: target, preview: preview ?? current.preview });
  };

  const end = (event: ReactPointerEvent<HTMLElement>) => {
    const current = dragRef.current;
    if (!current || current.pointer !== event.pointerId) return;
    update(null);
    const placed = current.preview ? findPage(current.preview, pageId) : null;
    const landed = placed ? editLayout(placed, orientation).get(current.id) : null;
    if (current.moved && current.preview && landed) {
      onCommit(current.preview, current.mode === "move" ? "Move" : "Resize");
    }
  };

  const nudge = (event: ReactKeyboardEvent<HTMLElement>, id: string) => {
    const delta: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    const step = delta[event.key];
    const origin = editRects.get(id);
    if (!step || !origin) return;
    event.preventDefault();
    const [dx, dy] = step;
    const target = event.shiftKey ? { ...origin, w: Math.max(1, origin.w + dx), h: Math.max(1, origin.h + dy) } : { ...origin, x: origin.x + dx, y: origin.y + dy };
    const next = placeWidget(body, pageId, id, target, orientation, narrow);
    if (next) onCommit(next, event.shiftKey ? "Resize" : "Move");
  };

  const clock = clockParts(now + env.offsetMs, env.zone);
  const hour = hourText(clock.hours, env.hourFormat);
  const invalid = drag?.moved === true && drag.preview === null;
  const ghostInvalid = drag?.moved === true && drag.preview !== null && !sameAsLanded(drag, pageId, orientation);

  return (
    <div ref={box} className="w-full">
      {scale > 0 && (
        <div className="mx-auto rounded-[10px] border border-hairline-strong bg-black p-[7px] shadow-[0_0_0_1px_rgba(0,0,0,0.6)]" style={{ width: screen.width * scale + 16 }}>
          <div style={{ width: screen.width * scale, height: screen.height * scale, overflow: "hidden", position: "relative" }}>
            <div
              className="dash"
              data-theme={shown.theme}
              data-accent={shown.appearance.accent ?? undefined}
              data-density={shown.appearance.density ?? undefined}
              style={{
                width: screen.width,
                height: screen.height,
                transform: `scale(${scale})`,
                transformOrigin: "0 0",
                ["--ed-scale" as string]: String(scale),
              }}
              onPointerDown={(event) => {
                if (event.target === event.currentTarget || (event.target as HTMLElement).classList.contains("dash-grid")) onSelect([], false);
              }}
            >
              <WidgetEnvContext value={env}>
                <div className="dash-shell">
                  {shown.display.header && (
                    <header className="dash-head" aria-hidden="true">
                      <span className="dash-lamp" data-link={snapshot.link} />
                      <span className="dash-head-name">{shown.name}</span>
                      {shown.pages.length > 1 && <span className="dash-head-page">{page.name}</span>}
                      <span className="dash-head-spacer" />
                      <span className="dash-head-time">
                        {hour.text}:{String(clock.minutes).padStart(2, "0")}
                        {hour.meridiem ?? ""}
                      </span>
                    </header>
                  )}
                  <div className="dash-stage" data-orientation={orientation}>
                    <PageGrid page={page} orientation={orientation} sources={snapshot.sources} lastSeen={snapshot.lastSeen} appearance={shown.appearance} layout={layout}>
                      {orientation === "landscape" &&
                        Array.from({ length: layout.columns * layout.rows }, (_, i) => (
                          <div key={`c${i}`} className="ed-cells" style={gridArea({ x: i % layout.columns, y: Math.floor(i / layout.columns), w: 1, h: 1 })} />
                        ))}
                      {page.widgets.map((widget) => {
                        const rect = layout.rects.get(widget.id);
                        if (!rect) return null;
                        const spec = widgetSpec(widget.type);
                        const name = widget.title ?? spec?.name ?? widget.type;
                        const dragging = drag?.id === widget.id;
                        return (
                          <button
                            key={`h-${widget.id}`}
                            type="button"
                            className="ed-box"
                            style={gridArea(rect)}
                            data-selected={selection.has(widget.id)}
                            data-dragging={dragging || undefined}
                            data-invalid={(dragging && invalid) || undefined}
                            data-widget-id={widget.id}
                            aria-pressed={selection.has(widget.id)}
                            aria-label={`${name}, ${describe(rect)}. Arrow keys move, Shift and arrows resize.`}
                            onPointerDown={(event) => {
                              begin(event, widget.id, "move");
                            }}
                            onPointerMove={move}
                            onPointerUp={end}
                            onPointerCancel={end}
                            onClick={(event) => {
                              if (!dragging) onSelect([widget.id], event.shiftKey || event.metaKey || event.ctrlKey);
                            }}
                            onKeyDown={(event) => {
                              nudge(event, widget.id);
                            }}
                          >
                            <span className="ed-tag">{name}</span>
                            <span
                              className="ed-handle"
                              aria-hidden="true"
                              onPointerDown={(event) => {
                                begin(event, widget.id, "resize");
                              }}
                              onPointerMove={move}
                              onPointerUp={end}
                              onPointerCancel={end}
                            />
                          </button>
                        );
                      })}
                      {drag?.moved && (ghostInvalid || invalid) && <div className="ed-ghost" data-invalid style={gridArea(clampGhost(drag.ghost, layout.columns))} />}
                    </PageGrid>
                  </div>
                </div>
              </WidgetEnvContext>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function clampGhost(rect: Rect, columns: number): Rect {
  const x = Math.max(0, Math.min(rect.x, columns - 1));
  const y = Math.max(0, rect.y);
  return { x, y, w: Math.max(1, Math.min(rect.w, columns - x)), h: Math.max(1, rect.h) };
}

/** Whether the widget landed where the pointer asked (else it was clamped or refused). */
function sameAsLanded(drag: Drag, pageId: string, orientation: Orientation): boolean {
  if (!drag.preview) return false;
  const page = findPage(drag.preview, pageId);
  const landed = page ? editLayout(page, orientation).get(drag.id) : undefined;
  return landed !== undefined && landed.x === drag.ghost.x && landed.y === drag.ghost.y && landed.w === drag.ghost.w && landed.h === drag.ghost.h;
}
