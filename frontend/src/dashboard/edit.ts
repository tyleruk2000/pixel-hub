/** Editing operations on a dashboard body. Pure: each returns a new body (or null if refused). */

import { autoPortrait, clampRect, freeSpot, moveInReadingOrder, pageLayout, placeWithFallback, placeWithPush, portraitSize, readingOrder, sameRect, validLayout, type Layout } from "./grid";
import { COLUMNS, MAX_PAGES, MAX_PORTRAIT_ROWS, MAX_ROWS, MAX_WIDGETS, MIN_ROWS, type DashboardBody, type Orientation, type Page, type Rect, type Widget } from "./model";

function uniqueId(prefix: string, taken: ReadonlySet<string>): string {
  for (let n = taken.size + 1; ; n += 1) {
    const id = `${prefix}${n.toString(36)}`;
    if (!taken.has(id)) return id;
  }
}

export function widgetIds(body: DashboardBody): Set<string> {
  return new Set(body.pages.flatMap((p) => p.widgets.map((w) => w.id)));
}

function replacePage(body: DashboardBody, pageId: string, change: (page: Page) => Page): DashboardBody {
  return { ...body, pages: body.pages.map((p) => (p.id === pageId ? change(p) : p)) };
}

export function findPage(body: DashboardBody, pageId: string): Page | undefined {
  return body.pages.find((p) => p.id === pageId);
}

/** Give every widget its automatic portrait place, so the owner can move them from there. */
export function toCustomPortrait(page: Page, narrow = false): Page {
  if (page.portrait === "custom") return page;
  const auto = autoPortrait(page.widgets, narrow);
  return { ...page, portrait: "custom", widgets: page.widgets.map((w) => ({ ...w, portrait: auto.get(w.id) ?? null })) };
}

export function toAutoPortrait(page: Page): Page {
  return { ...page, portrait: "auto", widgets: page.widgets.map((w) => ({ ...w, portrait: null })) };
}

function rectOf(widget: Widget, orientation: Orientation): Rect | null | undefined {
  return orientation === "landscape" ? widget.landscape : widget.portrait;
}

function withRect(widget: Widget, orientation: Orientation, rect: Rect): Widget {
  return orientation === "landscape" ? { ...widget, landscape: rect } : { ...widget, portrait: rect };
}

function withLayout(page: Page, orientation: Orientation, layout: Layout): Page {
  const widgets = page.widgets.map((widget) => {
    const placed = layout.get(widget.id);
    const previous = rectOf(widget, orientation);
    return placed && (!previous || !sameRect(previous, placed)) ? withRect(widget, orientation, placed) : widget;
  });
  return { ...page, portrait: orientation === "portrait" ? "custom" : page.portrait, widgets };
}

/**
 * Move or resize one widget, pushing what it covers downwards. A dragged widget
 * can settle in another place if pushing fails. Upright changes make the page custom.
 */
export function placeWidget(
  body: DashboardBody,
  pageId: string,
  widgetId: string,
  rect: Rect,
  orientation: Orientation,
  narrow = false,
  placement: "exact" | "drag" = "exact",
): DashboardBody | null {
  const page = findPage(body, pageId);
  if (!page) return null;
  const { columns, rects } = pageLayout(page, orientation, narrow);
  if (!rects.has(widgetId)) return null;
  const rows = orientation === "portrait" ? MAX_PORTRAIT_ROWS : page.rows;
  const next = placement === "drag"
    ? placeWithFallback(rects, widgetId, rect, columns, rows)
    : placeWithPush(rects, widgetId, clampRect(rect, columns, rows), rows);
  if (!next) return null;
  if ([...rects].every(([id, previous]) => {
    const placed = next.get(id);
    return placed && sameRect(previous, placed);
  })) return body;
  return replacePage(body, pageId, () => withLayout(page, orientation, next));
}

/** Move one widget up or down in the selected layout's reading order. */
export function reorderWidget(body: DashboardBody, pageId: string, widgetId: string, direction: -1 | 1, orientation: Orientation, narrow = false): DashboardBody | null {
  const page = findPage(body, pageId);
  if (!page) return null;
  const { columns, rects } = pageLayout(page, orientation, narrow);
  const rows = orientation === "portrait" ? MAX_PORTRAIT_ROWS : page.rows;
  const next = moveInReadingOrder(rects, widgetId, direction, columns, rows);
  return next ? replacePage(body, pageId, () => withLayout(page, orientation, next)) : null;
}

/** The layout an orientation shows while editing (custom portrait or automatic). */
export function editLayout(page: Page, orientation: Orientation, narrow = false): Map<string, Rect> {
  return pageLayout(page, orientation, narrow).rects;
}

export interface NewWidget {
  readonly type: string;
  readonly app: string | null;
  readonly options: Widget["options"];
  readonly size: { readonly w: number; readonly h: number };
  readonly title?: string | null;
}

export interface WidgetDrop {
  readonly x: number;
  readonly y: number;
  readonly orientation: Orientation;
  readonly narrow?: boolean;
}

/** Click to add at the first free place, or drop to add near a cell in either layout. */
export function addWidget(body: DashboardBody, pageId: string, widget: NewWidget, drop?: WidgetDrop): { body: DashboardBody; id: string } | { error: string } {
  const page = findPage(body, pageId);
  if (!page) return { error: "No such page" };
  if (page.widgets.length >= MAX_WIDGETS) return { error: `A page holds at most ${MAX_WIDGETS} widgets` };
  const full = { error: "There is no room for this widget. Add rows in the page settings, or make room." };
  const id = uniqueId("w", widgetIds(body));
  const landscape = pageLayout(page, "landscape");
  const placed = drop?.orientation === "landscape"
    ? placeWithFallback(landscape.rects, id, { x: drop.x, y: drop.y, ...widget.size }, landscape.columns, landscape.rows)
    : null;
  const spot = drop?.orientation === "landscape"
    ? placed?.get(id)
    : freeSpot([...landscape.rects.values()], widget.size.w, widget.size.h, COLUMNS, page.rows);
  if (!spot) return full;

  const created: Widget = { id, type: widget.type, app: widget.app, title: widget.title ?? null, options: widget.options, landscape: spot, portrait: null };
  let next: Page = { ...page, widgets: [...page.widgets, created] };
  if (placed) next = withLayout(next, "landscape", placed);
  if (drop?.orientation === "portrait") {
    const upright = pageLayout(page, "portrait", drop.narrow);
    const target = { x: drop.x, y: drop.y, ...portraitSize(spot, drop.narrow) };
    const layout = placeWithFallback(upright.rects, id, target, upright.columns, MAX_PORTRAIT_ROWS);
    if (!layout) return { error: "There is no room to drop this widget in the upright layout." };
    return { body: replacePage(body, pageId, () => withLayout(next, "portrait", layout)), id };
  }
  if (next.portrait === "custom" && page.widgets.every((w) => w.portrait)) {
    const rect = pageLayout(next, "portrait").rects.get(id);
    if (rect && rect.y + rect.h <= MAX_PORTRAIT_ROWS) {
      next = { ...next, widgets: next.widgets.map((w) => (w.id === id ? { ...w, portrait: rect } : w)) };
    }
  }
  return { body: replacePage(body, pageId, () => next), id };
}

export function updateWidget(body: DashboardBody, pageId: string, widgetId: string, change: (widget: Widget) => Widget): DashboardBody {
  return replacePage(body, pageId, (p) => ({ ...p, widgets: p.widgets.map((w) => (w.id === widgetId ? change(w) : w)) }));
}

export function removeWidgets(body: DashboardBody, pageId: string, ids: ReadonlySet<string>): DashboardBody {
  return replacePage(body, pageId, (p) => ({ ...p, widgets: p.widgets.filter((w) => !ids.has(w.id)) }));
}

/** Paste a whole selection or leave the original page intact. */
export function pasteWidgets(body: DashboardBody, pageId: string, widgets: readonly Widget[]): { body: DashboardBody; ids: string[] } {
  let next = body;
  const ids: string[] = [];
  for (const widget of widgets) {
    const result = addWidget(next, pageId, {
      type: widget.type,
      app: widget.app ?? null,
      options: widget.options,
      size: { w: widget.landscape.w, h: widget.landscape.h },
      title: widget.title ?? null,
    });
    if ("error" in result) return { body, ids: [] };
    next = updateWidget(result.body, pageId, result.id, (w) => ({
      ...widget,
      id: w.id,
      landscape: w.landscape,
      portrait: w.portrait ?? null,
    }));
    ids.push(result.id);
  }
  return { body: next, ids };
}

export type Alignment = "left" | "right" | "top" | "bottom" | "width" | "height";

/** Compute all proposed changes against the original grid, never pushing the anchor or bystanders. */
function transformSelection(
  body: DashboardBody, pageId: string, ids: ReadonlySet<string>, orientation: Orientation, narrow: boolean,
  transform: (rect: Rect, anchor: Rect) => Rect,
): DashboardBody | null {
  const page = findPage(body, pageId);
  if (!page) return null;
  const { columns, rects } = pageLayout(page, orientation, narrow);
  const anchor = rects.get([...ids][0] ?? "");
  if (!anchor) return null;
  let changed = false;
  for (const id of ids) {
    const rect = rects.get(id);
    if (!rect) return null;
    const next = transform(rect, anchor);
    if (!sameRect(next, rect)) changed = true;
    rects.set(id, next);
  }
  if (!changed) return body;
  if (!validLayout(rects, columns, orientation === "portrait" ? MAX_PORTRAIT_ROWS : page.rows)) return null;
  return replacePage(body, pageId, () => withLayout(page, orientation, rects));
}

export function moveSelection(body: DashboardBody, pageId: string, ids: ReadonlySet<string>, dx: number, dy: number, orientation: Orientation, narrow = false) {
  return transformSelection(body, pageId, ids, orientation, narrow, (rect) => ({ ...rect, x: rect.x + dx, y: rect.y + dy }));
}

export function alignWidgets(body: DashboardBody, pageId: string, ids: readonly string[], how: Alignment, orientation: Orientation, narrow = false) {
  return transformSelection(body, pageId, new Set(ids), orientation, narrow, (rect, anchor) => ({
    left: { ...rect, x: anchor.x },
    right: { ...rect, x: anchor.x + anchor.w - rect.w },
    top: { ...rect, y: anchor.y },
    bottom: { ...rect, y: anchor.y + anchor.h - rect.h },
    width: { ...rect, w: anchor.w },
    height: { ...rect, h: anchor.h },
  })[how]);
}

export type Arrangement = "columns" | "rows" | "feature" | "grid";

/** Fill a page in reading order. Round shared boundaries so no cells are lost to division. */
export function arrangePage(page: Page, preset: Arrangement, orientation: Orientation, narrow = false): Page | null {
  const { rects, columns, rows } = pageLayout(page, orientation, narrow);
  const ids = readingOrder(rects);
  const layout = new Map<string, Rect>();
  const first = preset === "feature" ? ids.shift() : undefined;
  const left = first ? columns * 2 / 3 : 0;
  const across = preset === "columns" ? 2 : preset === "grid" ? 3 : 1;
  const bands = Math.ceil(ids.length / across);
  const height = orientation === "portrait" ? Math.min(MAX_PORTRAIT_ROWS, Math.max(rows, bands * 3)) : rows;
  if (bands > height || !bands) return null;
  if (first) layout.set(first, { x: 0, y: 0, w: left, h: height });
  ids.forEach((id, i) => {
    const band = Math.floor(i / across);
    const count = Math.min(across, ids.length - band * across);
    const x = left + (i % across) * (columns - left) / count;
    const y = Math.round(band * height / bands);
    layout.set(id, { x, y, w: (columns - left) / count, h: Math.round((band + 1) * height / bands) - y });
  });
  return withLayout(page, orientation, layout);
}

export function addPage(body: DashboardBody, name: string): { body: DashboardBody; id: string } | null {
  if (body.pages.length >= MAX_PAGES) return null;
  const id = uniqueId("p", new Set(body.pages.map((p) => p.id)));
  return { body: { ...body, pages: [...body.pages, { id, name, rows: 8, portrait: "auto", widgets: [] }] }, id };
}

export function duplicatePage(body: DashboardBody, pageId: string): { body: DashboardBody; id: string } | null {
  const page = findPage(body, pageId);
  if (!page || body.pages.length >= MAX_PAGES) return null;
  const id = uniqueId("p", new Set(body.pages.map((p) => p.id)));
  const taken = widgetIds(body);
  const widgets = page.widgets.map((w) => {
    const newId = uniqueId("w", taken);
    taken.add(newId);
    return { ...w, id: newId };
  });
  const copy: Page = { ...page, id, name: `${page.name} copy`.slice(0, 60), widgets };
  const index = body.pages.indexOf(page);
  return { body: { ...body, pages: [...body.pages.slice(0, index + 1), copy, ...body.pages.slice(index + 1)] }, id };
}

export function removePage(body: DashboardBody, pageId: string): DashboardBody | null {
  if (body.pages.length <= 1) return null;
  return { ...body, pages: body.pages.filter((p) => p.id !== pageId) };
}

export function movePage(body: DashboardBody, pageId: string, delta: number): DashboardBody {
  const index = body.pages.findIndex((p) => p.id === pageId);
  const target = index + delta;
  if (index < 0 || target < 0 || target >= body.pages.length) return body;
  const pages = [...body.pages];
  const [page] = pages.splice(index, 1);
  if (page) pages.splice(target, 0, page);
  return { ...body, pages };
}

export function updatePage(body: DashboardBody, pageId: string, change: (page: Page) => Page): DashboardBody {
  return replacePage(body, pageId, change);
}

/** Change the landscape row count; refused if a widget would be cut off. */
export function setRows(body: DashboardBody, pageId: string, rows: number): DashboardBody | null {
  const page = findPage(body, pageId);
  if (!page) return null;
  const clamped = Math.max(MIN_ROWS, Math.min(MAX_ROWS, Math.round(rows)));
  if (page.widgets.some((w) => w.landscape.y + w.landscape.h > clamped)) return null;
  return replacePage(body, pageId, (p) => ({ ...p, rows: clamped }));
}
