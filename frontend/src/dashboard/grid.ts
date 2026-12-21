/**
 * Grid layout maths for dashboards: collisions, pushing widgets out of the way, free
 * spots, and the automatic portrait layout. Pure functions; the editor and the display
 * runtime share them.
 */

import { COLUMNS, PORTRAIT_COLUMNS, type Orientation, type Page, type Rect, type Widget } from "./model";

export function overlaps(a: Rect, b: Rect): boolean {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}

export function sameRect(a: Rect, b: Rect): boolean {
  return a.x === b.x && a.y === b.y && a.w === b.w && a.h === b.h;
}

/** Keep a rectangle on a `columns` × `rows` grid (it shrinks only if larger than the grid). */
export function clampRect(rect: Rect, columns: number, rows: number): Rect {
  const w = Math.max(1, Math.min(Math.round(rect.w), columns));
  const h = Math.max(1, Math.min(Math.round(rect.h), rows));
  const x = Math.max(0, Math.min(Math.round(rect.x), columns - w));
  const y = Math.max(0, Math.min(Math.round(rect.y), rows - h));
  return { x, y, w, h };
}

export type Layout = ReadonlyMap<string, Rect>;

export function readingOrder(layout: Layout): string[] {
  return [...layout].sort(([, a], [, b]) => a.y - b.y || a.x - b.x).map(([id]) => id);
}

function fits(rect: Rect, taken: readonly Rect[], columns: number, rows: number): boolean {
  return rect.x >= 0 && rect.y >= 0 && rect.x + rect.w <= columns && rect.y + rect.h <= rows &&
    !taken.some((other) => overlaps(rect, other));
}

export function validLayout(layout: Layout, columns: number, rows: number): boolean {
  const taken: Rect[] = [];
  for (const rect of layout.values()) {
    if (!fits(rect, taken, columns, rows)) return false;
    taken.push(rect);
  }
  return true;
}

function swapPositions(layout: Layout, a: string, b: string, columns: number, rows: number): Map<string, Rect> | null {
  const first = layout.get(a);
  const second = layout.get(b);
  if (!first || !second) return null;
  const next = new Map(layout);
  next.set(a, { ...first, x: second.x, y: second.y });
  next.set(b, { ...second, x: first.x, y: first.y });
  return validLayout(next, columns, rows) ? next : null;
}

/**
 * Put `id` at `rect` and push every widget it now covers straight down, below it,
 * cascading (each pushed widget pushes those it lands on). Pushed widgets then rise
 * into any room above them (such as the place the moved widget left). Returns the new
 * layout, or null when something would still end past `rows`.
 */
export function placeWithPush(layout: Layout, id: string, rect: Rect, rows: number): Map<string, Rect> | null {
  const next = new Map(layout);
  next.set(id, rect);
  const pushed = new Set<string>();
  const settle = (moverId: string, depth: number): boolean => {
    if (depth > 64) return false;
    const mover = next.get(moverId);
    if (!mover) return true;
    const hit = [...next.entries()]
      .filter(([other, r]) => other !== moverId && overlaps(r, mover))
      .sort(([, a], [, b]) => a.y - b.y || a.x - b.x);
    for (const [other, r] of hit) {
      const current = next.get(other) ?? r;
      if (!overlaps(current, mover)) continue;
      next.set(other, { ...current, y: mover.y + mover.h });
      pushed.add(other);
      if (!settle(other, depth + 1)) return false;
    }
    return true;
  };
  if (!settle(id, 0)) return null;
  const order = [...pushed].sort((a, b) => (next.get(a)?.y ?? 0) - (next.get(b)?.y ?? 0));
  for (const other of order) {
    const r = next.get(other);
    if (!r) continue;
    let y = r.y;
    const free = (top: number) => ![...next.entries()].some(([k, o]) => k !== other && overlaps(o, { ...r, y: top }));
    while (y > 0 && free(y - 1)) y -= 1;
    next.set(other, { ...r, y });
  }
  return [...next.values()].every((r) => r.y + r.h <= rows) ? next : null;
}

/** Try pushing, then an exchange of positions, then the closest free cell at the requested size. */
export function placeWithFallback(layout: Layout, id: string, rect: Rect, columns: number, rows: number): Map<string, Rect> | null {
  const target = clampRect(rect, columns, rows);
  const pushed = placeWithPush(layout, id, target, rows);
  if (pushed && validLayout(pushed, columns, rows)) return pushed;

  const current = layout.get(id);
  const remaining = new Map(layout);
  remaining.delete(id);
  const hits = [...remaining].filter(([, other]) => overlaps(target, other));
  const hit = hits.length === 1 ? hits[0]?.[0] : undefined;
  if (hit && current?.w === target.w && current.h === target.h) {
    const swapped = swapPositions(layout, id, hit, columns, rows);
    if (swapped) return swapped;
  }
  if (!validLayout(remaining, columns, rows)) return null;

  const taken = [...remaining.values()];
  let nearest: Rect | null = null;
  let distance = Infinity;
  for (let y = 0; y + target.h <= rows; y += 1) {
    for (let x = 0; x + target.w <= columns; x += 1) {
      const candidate = { ...target, x, y };
      const steps = Math.abs(target.x - x) + Math.abs(target.y - y);
      if (steps < distance && fits(candidate, taken, columns, rows)) {
        nearest = candidate;
        distance = steps;
      }
    }
  }
  return nearest ? new Map(layout).set(id, nearest) : null;
}

/** Exchange neighboring widgets in reading order, reflowing if their footprints do not fit the old slots. */
export function moveInReadingOrder(layout: Layout, id: string, direction: -1 | 1, columns: number, rows: number): Map<string, Rect> | null {
  const order = readingOrder(layout);
  const index = order.indexOf(id);
  const neighbor = order[index + direction];
  if (index < 0 || neighbor === undefined) return null;
  order[index] = neighbor;
  order[index + direction] = id;
  const swapped = swapPositions(layout, id, neighbor, columns, rows);
  if (swapped && readingOrder(swapped).every((key, i) => key === order[i])) return swapped;

  const next = new Map<string, Rect>();
  const taken: Rect[] = [];
  const totalCells = columns * rows;
  // Try alternate positions when a greedy choice blocks a later widget. Cap the
  // search so a densely packed page cannot stall the editor.
  const attemptLimit = totalCells * 8;
  let attempts = 0;
  const pack = (index: number, firstCell: number): boolean => {
    const key = order[index];
    if (key === undefined) return true;
    const rect = layout.get(key);
    if (!rect) return false;
    for (let cell = firstCell; cell < totalCells; cell += 1) {
      if (attempts >= attemptLimit) return false;
      attempts += 1;
      const candidate = { ...rect, x: cell % columns, y: Math.floor(cell / columns) };
      if (!fits(candidate, taken, columns, rows)) continue;
      next.set(key, candidate);
      taken.push(candidate);
      if (pack(index + 1, cell + 1)) return true;
      next.delete(key);
      taken.pop();
    }
    return false;
  };
  return pack(0, 0) ? next : null;
}

/** Slide widgets up into empty rows above them (reading order), as far as they go. */
export function compactUp(layout: Layout): Map<string, Rect> {
  const next = new Map<string, Rect>();
  const order = [...layout.entries()].sort(([, a], [, b]) => a.y - b.y || a.x - b.x);
  for (const [id, rect] of order) {
    let y = rect.y;
    while (y > 0 && ![...next.values()].some((r) => overlaps(r, { ...rect, y: y - 1 }))) y -= 1;
    next.set(id, { ...rect, y });
  }
  return next;
}

/** The first free `w` × `h` place (reading order), shrinking the size if the page is full. */
export function freeSpot(taken: readonly Rect[], w: number, h: number, columns: number, rows: number): Rect | null {
  for (let hh = Math.min(h, rows); hh >= 1; hh -= 1) {
    for (let ww = Math.min(w, columns); ww >= 1; ww -= 1) {
      for (let y = 0; y + hh <= rows; y += 1) {
        for (let x = 0; x + ww <= columns; x += 1) {
          const rect = { x, y, w: ww, h: hh };
          if (!taken.some((r) => overlaps(r, rect))) return rect;
        }
      }
    }
  }
  return null;
}

/**
 * The portrait size of a landscape widget on the 6-column grid. Wide widgets become
 * full width, middling ones half width (full width on narrow phones), small ones keep
 * their width; the height follows so the widget keeps about the same shape.
 */
export function portraitSize(rect: Rect, narrow = false): { w: number; h: number } {
  const w = rect.w >= 5 || (narrow && rect.w >= 3) ? PORTRAIT_COLUMNS : rect.w >= 3 || narrow ? 3 : rect.w;
  const h = Math.max(1, Math.round((rect.h * w) / rect.w));
  return { w, h };
}

/**
 * Pack widgets in landscape reading order onto the portrait grid. A widget never goes
 * above the one before it, so the upright page reads in the same order.
 */
export function autoPortrait(widgets: readonly Pick<Widget, "id" | "landscape">[], narrow = false): Map<string, Rect> {
  const placed = new Map<string, Rect>();
  const sorted = [...widgets].sort((a, b) => a.landscape.y - b.landscape.y || a.landscape.x - b.landscape.x);
  let floor = 0;
  for (const widget of sorted) {
    const { w, h } = portraitSize(widget.landscape, narrow);
    const taken = [...placed.values()];
    for (let y = floor; ; y += 1) {
      const x = Array.from({ length: PORTRAIT_COLUMNS - w + 1 }, (_, i) => i).find(
        (cx) => !taken.some((r) => overlaps(r, { x: cx, y, w, h })),
      );
      if (x !== undefined) {
        placed.set(widget.id, { x, y, w, h });
        floor = y;
        break;
      }
    }
  }
  return placed;
}

export interface PageLayout {
  readonly columns: number;
  readonly rows: number;
  readonly rects: Map<string, Rect>;
}

/** Where each widget of a page sits in an orientation (custom portrait falls back per widget). */
export function pageLayout(page: Page, orientation: Orientation, narrow = false): PageLayout {
  if (orientation === "landscape") {
    return { columns: COLUMNS, rows: page.rows, rects: new Map(page.widgets.map((w) => [w.id, w.landscape])) };
  }
  const auto = autoPortrait(page.widgets, narrow);
  const rects = new Map<string, Rect>();
  if (page.portrait === "custom") {
    for (const widget of page.widgets) if (widget.portrait) rects.set(widget.id, widget.portrait);
    // Widgets without a portrait place go below, in the automatic order.
    let bottom = Math.max(0, ...[...rects.values()].map((r) => r.y + r.h));
    for (const widget of page.widgets) {
      if (rects.has(widget.id)) continue;
      const { w, h } = portraitSize(widget.landscape, narrow);
      rects.set(widget.id, { x: 0, y: bottom, w, h });
      bottom += h;
    }
  } else {
    for (const [id, rect] of auto) rects.set(id, rect);
  }
  const rows = Math.max(1, ...[...rects.values()].map((r) => r.y + r.h));
  return { columns: PORTRAIT_COLUMNS, rows, rects };
}

/** Phones: half-width widgets would be too small to read. */
export const NARROW_PX = 600;

/** Portrait when the screen is clearly taller than wide. */
export function orientationFor(width: number, height: number): Orientation {
  return height > width * 1.05 ? "portrait" : "landscape";
}

/** CSS grid placement for a rectangle. */
export function gridArea(rect: Rect): { gridColumn: string; gridRow: string } {
  return { gridColumn: `${rect.x + 1} / span ${rect.w}`, gridRow: `${rect.y + 1} / span ${rect.h}` };
}
