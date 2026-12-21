/**
 * The editor's canvas: the dashboard drawn at a real screen's resolution with live data,
 * scaled to fit, with a handle layer on the same CSS grid for moving and resizing.
 */

import { useRef, useState, type DragEvent as ReactDragEvent, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";
import { clockParts, hourText } from "../../dashboard/adapters";
import { findPage, moveSelection, placeWidget } from "../../dashboard/edit";
import { clampRect, gridArea, NARROW_PX, pageLayout, sameRect } from "../../dashboard/grid";
import type { DashboardBody, Orientation, Rect } from "../../dashboard/model";
import { PageGrid } from "../../dashboard/runtime/PageGrid";
import type { Screen } from "../../dashboard/screens";
import type { StreamSnapshot } from "../../dashboard/stream";
import type { AppChoice } from "./WidgetFields";
import { editorName, paletteSpec, widgetSpec, type WidgetSpec } from "../../dashboard/widgets/catalogue";
import { WidgetEnvContext, type WidgetEnv } from "../../dashboard/widgets/context";
import { useSize } from "../../dashboard/widgets/useSize";
import { useNow } from "../../hooks/useNow";
import { PALETTE_WIDGET_TYPE } from "./Palette";

interface Drag {
  readonly id: string;
  readonly group: boolean;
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
  readonly apps: readonly AppChoice[];
  readonly body: DashboardBody;
  readonly pageId: string;
  readonly orientation: Orientation;
  readonly screen: Screen;
  readonly snapshot: StreamSnapshot;
  readonly env: WidgetEnv;
  readonly multi: boolean;
  readonly selection: ReadonlySet<string>;
  readonly onSelect: (ids: string[], additive: boolean) => void;
  readonly onCommit: (body: DashboardBody, label: string) => void;
  readonly onPaletteDrop: (spec: WidgetSpec, cell: Pick<Rect, "x" | "y">) => void;
  readonly maxHeight: number;
}

function describe(rect: Rect): string {
  return `column ${rect.x + 1}, row ${rect.y + 1}, ${rect.w} by ${rect.h}`;
}

export function EditorCanvas({ apps, body, pageId, orientation, screen, snapshot, env, selection, multi, onSelect, onCommit, onPaletteDrop, maxHeight }: EditorCanvasProps) {
  const [box, available] = useSize();
  const [drag, setDrag] = useState<Drag | null>(null);
  const [dropCell, setDropCell] = useState<Rect | null>(null);
  const moved = useRef(false);
  const dragRef = useRef<Drag | null>(null);
  const now = useNow(10_000);
  const shown = drag?.preview ?? body;
  const page = findPage(shown, pageId);
  const scale = available.width > 16 ? Math.min(1, (available.width - 16) / screen.width, maxHeight / screen.height) : 0;

  const update = (next: Drag | null) => {
    dragRef.current = next;
    setDrag(next);
  };

  if (!page) return null;
  const narrow = screen.width < NARROW_PX;
  const layout = pageLayout(page, orientation, narrow);

  const begin = (event: ReactPointerEvent<HTMLElement>, id: string, mode: Drag["mode"]) => {
    if (event.button !== 0) return;
    event.stopPropagation();
    moved.current = false;
    const grid = event.currentTarget.closest(".dash-grid");
    const origin = layout.rects.get(id);
    if (!grid || !origin) return;
    const rect = grid.getBoundingClientRect();
    event.currentTarget.setPointerCapture(event.pointerId);
    const additive = multi || event.shiftKey || event.ctrlKey || event.metaKey;
    const group = mode === "move" && selection.size > 1 && selection.has(id);
    if (!group && !additive) onSelect([id], false);
    update({
      id,
      mode,
      group,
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
    moved.current = true;
    const o = current.origin;
    const spec = widgetSpec(page.widgets.find((w) => w.id === current.id)?.type ?? "");
    const minW = Math.min(spec?.min.w ?? 1, layout.columns);
    const minH = spec?.min.h ?? 1;
    const target =
      current.mode === "move"
        ? { ...o, x: o.x + dx, y: o.y + dy }
        : { ...o, w: Math.max(minW, Math.min(layout.columns - o.x, o.w + dx)), h: Math.max(minH, o.h + dy) };
    if (target.x === current.ghost.x && target.y === current.ghost.y && target.w === current.ghost.w && target.h === current.ghost.h && current.moved) return;
    const preview = current.group
      ? moveSelection(body, pageId, selection, dx, dy, orientation, narrow)
      : placeWidget(body, pageId, current.id, target, orientation, narrow, current.mode === "move" ? "drag" : "exact");
    update({ ...current, moved: true, ghost: target, preview });
  };

  const end = (event: ReactPointerEvent<HTMLElement>) => {
    const current = dragRef.current;
    if (!current || current.pointer !== event.pointerId) return;
    update(null);
    if (event.type === "pointerup" && current.moved && current.preview && current.preview !== body) {
      onCommit(current.preview, current.mode === "move" ? "Move" : "Resize");
    }
  };

  const nudge = (event: ReactKeyboardEvent<HTMLElement>, id: string) => {
    const delta: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    const step = delta[event.key];
    const origin = layout.rects.get(id);
    if (!step || !origin) return;
    event.preventDefault();
    const [dx, dy] = step;
    const target = event.shiftKey ? { ...origin, w: Math.max(1, origin.w + dx), h: Math.max(1, origin.h + dy) } : { ...origin, x: origin.x + dx, y: origin.y + dy };
    const next = !event.shiftKey && selection.size > 1 && selection.has(id)
      ? moveSelection(body, pageId, selection, dx, dy, orientation, narrow)
      : placeWidget(body, pageId, id, target, orientation, narrow);
    if (next && next !== body) onCommit(next, event.shiftKey ? "Resize" : "Move");
  };

  const paletteCell = (event: ReactDragEvent<HTMLElement>): Rect | null => {
    if (!event.dataTransfer.types.includes(PALETTE_WIDGET_TYPE)) return null;
    const grid = event.currentTarget.querySelector(".dash-grid");
    if (!grid) return null;
    const bounds = grid.getBoundingClientRect();
    const style = getComputedStyle(grid);
    const pitchX = (bounds.width + parseFloat(style.columnGap) * scale) / layout.columns;
    const pitchY = (bounds.height + parseFloat(style.rowGap) * scale) / layout.rows;
    const x = Math.floor((event.clientX - bounds.left) / pitchX);
    const y = Math.floor((event.clientY - bounds.top) / pitchY);
    return clampRect({ x, y, w: 1, h: 1 }, layout.columns, layout.rows + (orientation === "portrait" ? 1 : 0));
  };

  const clock = clockParts(now + env.offsetMs, env.zone);
  const hour = hourText(clock.hours, env.hourFormat);
  const landed = drag ? layout.rects.get(drag.id) : undefined;
  const invalid = drag?.moved === true && (drag.preview === null || drag.preview === body && !sameRect(drag.ghost, drag.origin));
  const showGhost = drag?.moved === true && (invalid || !landed || !sameRect(drag.ghost, landed));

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
                  <div
                    className="dash-stage"
                    data-orientation={orientation}
                    data-palette-drop={dropCell ? true : undefined}
                    onDragOver={(event) => {
                      const cell = paletteCell(event);
                      if (!cell) return;
                      event.preventDefault();
                      event.dataTransfer.dropEffect = "copy";
                      setDropCell((previous) => previous && sameRect(previous, cell) ? previous : cell);
                    }}
                    onDragLeave={(event) => {
                      if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDropCell(null);
                    }}
                    onDrop={(event) => {
                      const cell = paletteCell(event);
                      if (!cell) return;
                      event.preventDefault();
                      setDropCell(null);
                      const spec = paletteSpec(event.dataTransfer.getData(PALETTE_WIDGET_TYPE));
                      if (spec) onPaletteDrop(spec, cell);
                    }}
                  >
                    <PageGrid page={page} orientation={orientation} sources={snapshot.sources} lastSeen={snapshot.lastSeen} appearance={shown.appearance} layout={layout}>
                      {orientation === "landscape" &&
                        Array.from({ length: layout.columns * layout.rows }, (_, i) => (
                          <div key={`c${i}`} className="ed-cells" style={gridArea({ x: i % layout.columns, y: Math.floor(i / layout.columns), w: 1, h: 1 })} />
                        ))}
                      {page.widgets.map((widget) => {
                        const rect = layout.rects.get(widget.id);
                        if (!rect) return null;
                        const name = editorName(widget, apps);
                        const dragging = drag?.id === widget.id || (drag?.group && selection.has(widget.id));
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
                              const additive = multi || event.shiftKey || event.metaKey || event.ctrlKey;
                              if (event.detail === 0 || (!moved.current && (additive || selection.size > 1))) onSelect([widget.id], additive);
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
                      {showGhost && <div className="ed-ghost" aria-hidden="true" data-invalid={invalid || undefined} style={gridArea(clampRect(drag.ghost, layout.columns, layout.rows))} />}
                      {dropCell && dropCell.y < layout.rows && <div className="ed-ghost ed-drop-cell" aria-hidden="true" style={gridArea(dropCell)} />}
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
