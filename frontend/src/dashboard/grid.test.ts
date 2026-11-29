import { describe, expect, it } from "vitest";
import { autoPortrait, clampRect, compactUp, freeSpot, orientationFor, overlaps, pageLayout, placeWithPush, portraitSize } from "./grid";
import type { Page, Rect } from "./model";

const r = (x: number, y: number, w: number, h: number): Rect => ({ x, y, w, h });

describe("overlaps and clamping", () => {
  it("treats touching edges as free", () => {
    expect(overlaps(r(0, 0, 2, 2), r(2, 0, 2, 2))).toBe(false);
    expect(overlaps(r(0, 0, 2, 2), r(1, 1, 2, 2))).toBe(true);
  });
  it("keeps a rectangle on the grid", () => {
    expect(clampRect(r(11, 7, 4, 3), 12, 8)).toEqual(r(8, 5, 4, 3));
    expect(clampRect(r(-2, -1, 20, 1), 12, 8)).toEqual(r(0, 0, 12, 1));
  });
});

describe("placeWithPush", () => {
  const layout = new Map([
    ["a", r(0, 0, 4, 2)],
    ["b", r(0, 2, 4, 2)],
    ["c", r(4, 0, 4, 4)],
  ]);
  it("pushes covered widgets down, cascading", () => {
    const next = placeWithPush(layout, "c", r(0, 1, 4, 2), 12);
    expect(next?.get("c")).toEqual(r(0, 1, 4, 2));
    expect(next?.get("a")).toEqual(r(0, 3, 4, 2));
    expect(next?.get("b")).toEqual(r(0, 5, 4, 2));
  });
  it("refuses a move that pushes past the last row", () => {
    expect(placeWithPush(layout, "c", r(0, 1, 4, 2), 6)).toBeNull();
  });
  it("leaves the layout alone when nothing is covered", () => {
    const next = placeWithPush(layout, "c", r(8, 0, 4, 4), 8);
    expect(next?.get("a")).toEqual(r(0, 0, 4, 2));
  });
});

describe("free spots and compaction", () => {
  it("finds the first free place in reading order", () => {
    expect(freeSpot([r(0, 0, 4, 2)], 4, 2, 12, 8)).toEqual(r(4, 0, 4, 2));
  });
  it("shrinks the widget when the page is full", () => {
    expect(freeSpot([r(0, 0, 12, 7)], 4, 3, 12, 8)).toEqual(r(0, 7, 4, 1));
    expect(freeSpot([r(0, 0, 12, 8)], 1, 1, 12, 8)).toBeNull();
  });
  it("slides widgets up into empty rows", () => {
    const next = compactUp(new Map([["a", r(0, 3, 2, 2)], ["b", r(0, 6, 2, 1)]]));
    expect(next.get("a")).toEqual(r(0, 0, 2, 2));
    expect(next.get("b")).toEqual(r(0, 2, 2, 1));
  });
});

describe("portrait", () => {
  it("keeps each widget's shape on six columns", () => {
    expect(portraitSize(r(0, 0, 8, 3))).toEqual({ w: 6, h: 2 });
    expect(portraitSize(r(0, 0, 4, 3))).toEqual({ w: 3, h: 2 });
    expect(portraitSize(r(0, 0, 2, 2))).toEqual({ w: 2, h: 2 });
  });
  it("packs in landscape reading order", () => {
    const placed = autoPortrait([
      { id: "clock", landscape: r(0, 0, 4, 3) },
      { id: "chart", landscape: r(0, 3, 12, 3) },
      { id: "sun", landscape: r(4, 0, 4, 3) },
    ]);
    expect(placed.get("clock")).toEqual(r(0, 0, 3, 2));
    expect(placed.get("sun")).toEqual(r(3, 0, 3, 2));
    expect(placed.get("chart")).toEqual(r(0, 2, 6, 2));
  });
  it("uses custom places and appends widgets without one", () => {
    const page: Page = {
      id: "p1",
      name: "x",
      rows: 8,
      portrait: "custom",
      widgets: [
        { id: "a", type: "note", options: {}, landscape: r(0, 0, 4, 2), portrait: r(0, 0, 6, 3) },
        { id: "b", type: "note", options: {}, landscape: r(4, 0, 4, 2) },
      ],
    };
    const layout = pageLayout(page, "portrait");
    expect(layout.rects.get("b")).toEqual(r(0, 3, 3, 2));
    expect(layout.rows).toBe(5);
  });
  it("chooses portrait only for clearly tall screens", () => {
    expect(orientationFor(1080, 1920)).toBe("portrait");
    expect(orientationFor(1024, 1060)).toBe("landscape");
  });
});
