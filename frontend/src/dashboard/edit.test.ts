import { describe, expect, it } from "vitest";
import { addPage, addWidget, alignWidgets, arrangePage, duplicatePage, moveSelection, pasteWidgets, placeWidget, removePage, reorderWidget, setRows } from "./edit";
import { overlaps, pageLayout, readingOrder } from "./grid";
import { sourcesOf, type DashboardBody, type Widget } from "./model";

const w = (id: string, x: number, y: number, ww: number, h: number): Widget => ({ id, type: "note", options: {}, landscape: { x, y, w: ww, h } });

const body: DashboardBody = {
  name: "Test",
  theme: "instrument",
  appearance: {},
  display: { rotate: false, dwell_s: 30, header: true, burn_in: { shift: true, dim_after_min: 0, night_screen: false } },
  access: "private",
  public_control: false,
  pages: [{ id: "p1", name: "One", rows: 6, portrait: "auto", widgets: [w("w1", 0, 0, 4, 2), w("w2", 4, 0, 4, 2)] }],
};

function must<T>(value: T | null | undefined): T {
  if (value === null || value === undefined) throw new Error("expected a value");
  return value;
}

describe("editing", () => {
  it("keeps stack child settings when pasting and duplicating a page and deduplicates their sources", () => {
    const stack: Widget = {
      ...w("w1", 0, 0, 4, 2),
      type: "stack",
      options: { interval_s: 9 },
      children: [
        { id: "w1", type: "value", app: "weather", options: { path: "current.temp" }, appearance: { accent: "cyan" } },
        { id: "w2", type: "gauge", app: "weather", options: { path: "current.humidity" } },
        { id: "w3", type: "system.health", app: "@system", options: {} },
      ],
    };
    const page = { ...must(body.pages[0]), widgets: [stack] };
    const original = { ...body, pages: [page] };
    const pasted = pasteWidgets(original, page.id, [stack]);
    expect(pasted.ids).toHaveLength(1);
    expect(pasted.body.pages[0]?.widgets.at(-1)?.children).toEqual(stack.children);
    expect(duplicatePage(original, page.id)?.body.pages[1]?.widgets[0]?.children).toEqual(stack.children);
    expect(sourcesOf(pasted.body)).toEqual(["@system", "weather"]);
  });

  it("adds a widget at the first free place", () => {
    const result = addWidget(body, "p1", { type: "note", app: null, options: {}, size: { w: 4, h: 2 } });
    if ("error" in result) throw new Error(result.error);
    expect(result.body.pages[0]?.widgets.at(-1)?.landscape).toEqual({ x: 8, y: 0, w: 4, h: 2 });
  });
  it("says when the page is full", () => {
    const full = { ...body, pages: [{ ...must(body.pages[0]), rows: 2, widgets: [w("w1", 0, 0, 12, 2)] }] };
    expect(addWidget(full, "p1", { type: "note", app: null, options: {}, size: { w: 1, h: 1 } })).toHaveProperty("error");
  });
  it("adds a dropped widget at the requested cell without affecting its click placement", () => {
    const spec = { type: "note", app: null, options: {}, size: { w: 3, h: 2 } };
    const result = addWidget(body, "p1", spec, { x: 9, y: 4, orientation: "landscape" });
    if ("error" in result) throw new Error(result.error);
    expect(result.body.pages[0]?.widgets.at(-1)?.landscape).toEqual({ x: 9, y: 4, w: 3, h: 2 });
  });
  it("makes an upright drop custom and finds a non-overlapping spot", () => {
    const spec = { type: "note", app: null, options: {}, size: { w: 3, h: 2 } };
    const result = addWidget(body, "p1", spec, { x: 0, y: 0, orientation: "portrait", narrow: true });
    if ("error" in result) throw new Error(result.error);
    const page = must(result.body.pages[0]);
    expect(page.portrait).toBe("custom");
    expect(page.widgets.at(-1)?.portrait).toEqual({ x: 0, y: 0, w: 6, h: 4 });
    expect(page.widgets.slice(0, 2).map((widget) => widget.landscape)).toEqual(body.pages[0]?.widgets.map((widget) => widget.landscape));
    expect(page.widgets.slice(0, 2).every((widget) => !overlaps(must(widget.portrait), must(page.widgets.at(-1)?.portrait)))).toBe(true);
  });
  it("preserves implicit custom portrait positions when dropping in landscape", () => {
    const page = must(body.pages[0]);
    const first = { ...must(page.widgets[0]), portrait: { x: 0, y: 0, w: 3, h: 2 } };
    const older = { ...body, pages: [{ ...page, portrait: "custom" as const, widgets: [first, must(page.widgets[1])] }] };
    const spec = { type: "note", app: null, options: {}, size: { w: 3, h: 2 } };
    const result = addWidget(older, "p1", spec, { x: 9, y: 4, orientation: "landscape" });
    if ("error" in result) throw new Error(result.error);
    const layout = pageLayout(must(result.body.pages[0]), "portrait");
    expect(layout.rects.get("w2")).toEqual({ x: 0, y: 2, w: 3, h: 2 });
    expect(layout.rects.get(result.id)).toEqual({ x: 0, y: 4, w: 3, h: 2 });
  });
  it("moves with push, and refuses what does not fit", () => {
    const moved = placeWidget(body, "p1", "w2", { x: 0, y: 0, w: 4, h: 2 }, "landscape");
    expect(moved?.pages[0]?.widgets.find((x) => x.id === "w1")?.landscape).toEqual({ x: 0, y: 2, w: 4, h: 2 });
    expect(placeWidget(body, "p1", "w2", { x: 0, y: 0, w: 4, h: 6 }, "landscape")).toBeNull();
  });
  it("uses the fallback for a drag without changing exact placement", () => {
    const dense = { ...body, pages: [{ ...must(body.pages[0]), rows: 2 }] };
    const rect = { x: 4, y: 0, w: 4, h: 2 };
    expect(placeWidget(dense, "p1", "w1", rect, "landscape")).toBeNull();
    const moved = must(placeWidget(dense, "p1", "w1", rect, "landscape", false, "drag"));
    expect(moved.pages[0]?.widgets[0]?.landscape).toEqual(rect);
    expect(moved.pages[0]?.widgets[1]?.landscape.x).toBe(0);
  });
  it("turns an automatic portrait page custom when a widget is moved upright", () => {
    const moved = placeWidget(body, "p1", "w2", { x: 0, y: 0, w: 6, h: 2 }, "portrait");
    const page = moved?.pages[0];
    expect(page?.portrait).toBe("custom");
    expect(page?.widgets.find((x) => x.id === "w2")?.portrait).toEqual({ x: 0, y: 0, w: 6, h: 2 });
    expect(page?.widgets.find((x) => x.id === "w1")?.portrait?.y).toBe(2);
  });
  it("reorders upright positions while keeping the landscape layout and sizes", () => {
    const original = must(body.pages[0]);
    const next = must(reorderWidget(body, "p1", "w2", -1, "portrait", true));
    const page = must(next.pages[0]);
    expect(page.portrait).toBe("custom");
    expect(page.widgets.map((widget) => widget.landscape)).toEqual(original.widgets.map((widget) => widget.landscape));
    expect(readingOrder(pageLayout(page, "portrait", true).rects)).toEqual(["w2", "w1"]);
    expect(page.widgets[1]?.portrait).toEqual({ x: 0, y: 0, w: 6, h: 3 });
    expect(original.portrait).toBe("auto");
  });
  it("repacks different sizes into valid positions when their slots cannot be exchanged", () => {
    const mixed = { ...body, pages: [{ ...must(body.pages[0]), widgets: [w("a", 0, 0, 8, 1), w("b", 8, 0, 4, 2), w("c", 0, 1, 4, 2)] }] };
    const next = must(reorderWidget(mixed, "p1", "b", -1, "landscape"));
    const page = must(next.pages[0]);
    const layout = pageLayout(page, "landscape");
    expect(readingOrder(layout.rects)).toEqual(["b", "a", "c"]);
    expect([...layout.rects.values()]).toEqual([
      { x: 4, y: 0, w: 8, h: 1 },
      { x: 0, y: 0, w: 4, h: 2 },
      { x: 4, y: 1, w: 4, h: 2 },
    ]);
  });
  it("aligns to the first selected widget", () => {
    const tall = must(placeWidget(body, "p1", "w2", { x: 4, y: 0, w: 4, h: 3 }, "landscape"));
    const aligned = alignWidgets(tall, "p1", ["w1", "w2"], "height", "landscape");
    expect(aligned?.pages[0]?.widgets.find((x) => x.id === "w2")?.landscape.h).toBe(2);
  });
  it("pastes copies with new ids", () => {
    const { body: next, ids } = pasteWidgets(body, "p1", [w("w1", 0, 0, 2, 2)]);
    expect(ids).toHaveLength(1);
    expect(ids[0]).not.toBe("w1");
    expect(next.pages[0]?.widgets).toHaveLength(3);
  });
  it("manages pages", () => {
    const added = addPage(body, "Two");
    expect(added?.body.pages).toHaveLength(2);
    const copy = duplicatePage(body, "p1");
    const ids = copy?.body.pages.flatMap((p) => p.widgets.map((x) => x.id)) ?? [];
    expect(new Set(ids).size).toBe(ids.length);
    expect(removePage(body, "p1")).toBeNull();
    expect(setRows(body, "p1", 1)?.pages[0]?.rows).toBe(2);
    const low = must(placeWidget(body, "p1", "w2", { x: 4, y: 4, w: 4, h: 2 }, "landscape"));
    expect(setRows(low, "p1", 5)).toBeNull();
    expect(setRows(body, "p1", 8)?.pages[0]?.rows).toBe(8);
  });
});

describe("group layout", () => {
  const page = must(body.pages[0]);
  const ids = new Set(["w1", "w2"]);
  it("moves the entire group or nothing, leaving other widgets alone", () => {
    const blocked = { ...body, pages: [{ ...page, widgets: [...page.widgets, w("w3", 4, 3, 4, 2)] }] };
    expect(moveSelection(blocked, "p1", ids, 0, 2, "landscape")).toBeNull();
    expect(moveSelection(body, "p1", ids, -1, 0, "landscape")).toBeNull();
    expect(moveSelection(body, "p1", ids, 1, 2, "landscape")?.pages[0]?.widgets.map((item) => item.landscape)).toEqual([
      { x: 1, y: 2, w: 4, h: 2 }, { x: 5, y: 2, w: 4, h: 2 },
    ]);
    expect(moveSelection(body, "p1", ids, 0, 1, "portrait", true)?.pages[0]?.widgets.map((item) => item.portrait)).toEqual([
      { x: 0, y: 1, w: 6, h: 3 }, { x: 0, y: 4, w: 6, h: 3 },
    ]);
  });
  it("keeps the first selection fixed and refuses impossible alignment", () => {
    expect(alignWidgets(body, "p1", ["w1", "w2"], "left", "landscape")).toBeNull();
    expect(alignWidgets(body, "p1", ["w1", "w2"], "top", "portrait", true)).toBeNull();
    const moved = must(placeWidget(body, "p1", "w2", { x: 2, y: 3, w: 2, h: 1 }, "landscape"));
    expect(alignWidgets(moved, "p1", ["w2", "w1"], "right", "landscape")).toBe(moved);
    expect(alignWidgets(moved, "p1", ["w1", "w2"], "left", "landscape")?.pages[0]?.widgets[1]?.landscape.x).toBe(0);
  });
  it("never pastes a partial selection", () => {
    const dense = { ...body, pages: [{ ...page, rows: 2 }] };
    expect(pasteWidgets(dense, "p1", page.widgets)).toEqual({ body: dense, ids: [] });
  });
  it("fills the page in reading order without replacing widget data", () => {
    const mixed = { ...page, widgets: [w("w3", 0, 3, 3, 2), ...page.widgets] };
    const next = must(arrangePage(mixed, "columns", "landscape"));
    expect(next.widgets.map((item) => item.landscape)).toEqual([
      { x: 0, y: 3, w: 12, h: 3 }, { x: 0, y: 0, w: 6, h: 3 }, { x: 6, y: 0, w: 6, h: 3 },
    ]);
    expect(arrangePage(mixed, "feature", "landscape")?.widgets[1]?.landscape).toEqual({ x: 0, y: 0, w: 8, h: 6 });
    const upright = must(arrangePage(mixed, "columns", "portrait", true));
    expect(upright.portrait).toBe("custom");
    expect(upright.widgets.map((item) => item.landscape)).toEqual(mixed.widgets.map((item) => item.landscape));
    expect(upright.widgets[1]?.portrait?.w).toBe(3);
    expect(arrangePage({ ...mixed, rows: 2 }, "rows", "landscape")).toBeNull();
  });
});
