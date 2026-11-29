/** Editing operations on a dashboard body. Pure: each returns a new body (or null if refused). */

import { autoPortrait, clampRect, freeSpot, pageLayout, placeWithPush } from "./grid";
import { COLUMNS, MAX_PAGES, MAX_ROWS, MAX_WIDGETS, MIN_ROWS, PORTRAIT_COLUMNS, type DashboardBody, type Orientation, type Page, type Rect, type Widget } from "./model";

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

const PORTRAIT_EDIT_ROWS = 96;

/**
 * Move or resize one widget, pushing what it covers downwards. Editing the portrait
 * layout of an automatic page makes it custom first. Null when it does not fit.
 */
export function placeWidget(body: DashboardBody, pageId: string, widgetId: string, rect: Rect, orientation: Orientation, narrow = false): DashboardBody | null {
  const original = findPage(body, pageId);
  if (!original) return null;
  const page = orientation === "portrait" ? toCustomPortrait(original, narrow) : original;
  const columns = orientation === "landscape" ? COLUMNS : PORTRAIT_COLUMNS;
  const rows = orientation === "landscape" ? page.rows : PORTRAIT_EDIT_ROWS;
  const layout = new Map(page.widgets.map((w) => [w.id, rectOf(w, orientation) ?? { x: 0, y: rows - 1, w: 1, h: 1 }]));
  const next = placeWithPush(layout, widgetId, clampRect(rect, columns, rows), rows);
  if (!next) return null;
  const widgets = page.widgets.map((w) => {
    const placed = next.get(w.id);
    return placed ? withRect(w, orientation, placed) : w;
  });
  return replacePage(body, pageId, () => ({ ...page, widgets }));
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

/** Add a widget at the first free place (smaller if the page is full). */
export function addWidget(body: DashboardBody, pageId: string, widget: NewWidget): { body: DashboardBody; id: string } | { error: string } {
  const page = findPage(body, pageId);
  if (!page) return { error: "No such page" };
  if (page.widgets.length >= MAX_WIDGETS) return { error: `A page holds at most ${MAX_WIDGETS} widgets` };
  const spot = freeSpot(
    page.widgets.map((w) => w.landscape),
    widget.size.w,
    widget.size.h,
    COLUMNS,
    page.rows,
  );
  if (!spot) return { error: "This page is full. Add rows in the page settings, or make room." };
  const id = uniqueId("w", widgetIds(body));
  const created: Widget = { id, type: widget.type, app: widget.app, title: widget.title ?? null, options: widget.options, landscape: spot, portrait: null };
  let next = replacePage(body, pageId, (p) => ({ ...p, widgets: [...p.widgets, created] }));
  if (page.portrait === "custom") {
    const target = findPage(next, pageId);
    if (target) {
      const layout = pageLayout(target, "portrait");
      next = replacePage(next, pageId, (p) => ({
        ...p,
        widgets: p.widgets.map((w) => (w.id === id ? { ...w, portrait: layout.rects.get(id) ?? null } : w)),
      }));
    }
  }
  return { body: next, id };
}

export function updateWidget(body: DashboardBody, pageId: string, widgetId: string, change: (widget: Widget) => Widget): DashboardBody {
  return replacePage(body, pageId, (p) => ({ ...p, widgets: p.widgets.map((w) => (w.id === widgetId ? change(w) : w)) }));
}

export function removeWidgets(body: DashboardBody, pageId: string, ids: ReadonlySet<string>): DashboardBody {
  return replacePage(body, pageId, (p) => ({ ...p, widgets: p.widgets.filter((w) => !ids.has(w.id)) }));
}

/** Copies of widgets placed at free spots; returns the new ids (some may not fit). */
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
    if ("error" in result) break;
    next = updateWidget(result.body, pageId, result.id, (w) => ({ ...w, appearance: widget.appearance ?? {} }));
    ids.push(result.id);
  }
  return { body: next, ids };
}

export type Alignment = "left" | "top" | "width" | "height";

/** Line up several widgets with the first one selected (each move pushes as usual). */
export function alignWidgets(body: DashboardBody, pageId: string, ids: readonly string[], how: Alignment, orientation: Orientation): DashboardBody | null {
  const page = findPage(body, pageId);
  const [first, ...rest] = ids;
  if (!page || first === undefined) return null;
  let next: DashboardBody | null = body;
  for (const id of rest) {
    if (next === null) return null;
    const current = findPage(next, pageId);
    if (!current) return null;
    const layout = editLayout(current, orientation);
    const anchor = layout.get(first);
    const rect = layout.get(id);
    if (!anchor || !rect) continue;
    const target = {
      left: { ...rect, x: anchor.x },
      top: { ...rect, y: anchor.y },
      width: { ...rect, w: anchor.w },
      height: { ...rect, h: anchor.h },
    }[how];
    next = placeWidget(next, pageId, id, target, orientation);
  }
  return next;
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
