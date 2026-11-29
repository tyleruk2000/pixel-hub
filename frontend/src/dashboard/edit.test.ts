import { describe, expect, it } from "vitest";
import { addPage, addWidget, alignWidgets, duplicatePage, pasteWidgets, placeWidget, removePage, setRows } from "./edit";
import type { DashboardBody, Widget } from "./model";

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
  it("adds a widget at the first free place", () => {
    const result = addWidget(body, "p1", { type: "note", app: null, options: {}, size: { w: 4, h: 2 } });
    if ("error" in result) throw new Error(result.error);
    expect(result.body.pages[0]?.widgets.at(-1)?.landscape).toEqual({ x: 8, y: 0, w: 4, h: 2 });
  });
  it("says when the page is full", () => {
    const full = { ...body, pages: [{ ...must(body.pages[0]), rows: 2, widgets: [w("w1", 0, 0, 12, 2)] }] };
    expect(addWidget(full, "p1", { type: "note", app: null, options: {}, size: { w: 1, h: 1 } })).toHaveProperty("error");
  });
  it("moves with push, and refuses what does not fit", () => {
    const moved = placeWidget(body, "p1", "w2", { x: 0, y: 0, w: 4, h: 2 }, "landscape");
    expect(moved?.pages[0]?.widgets.find((x) => x.id === "w1")?.landscape).toEqual({ x: 0, y: 2, w: 4, h: 2 });
    expect(placeWidget(body, "p1", "w2", { x: 0, y: 0, w: 4, h: 6 }, "landscape")).toBeNull();
  });
  it("turns an automatic portrait page custom when a widget is moved upright", () => {
    const moved = placeWidget(body, "p1", "w2", { x: 0, y: 0, w: 6, h: 2 }, "portrait");
    const page = moved?.pages[0];
    expect(page?.portrait).toBe("custom");
    expect(page?.widgets.find((x) => x.id === "w2")?.portrait).toEqual({ x: 0, y: 0, w: 6, h: 2 });
    expect(page?.widgets.find((x) => x.id === "w1")?.portrait?.y).toBe(2);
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
