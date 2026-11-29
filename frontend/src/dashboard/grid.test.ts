import { describe, expect, it } from "vitest";
import { autoPortrait, clampRect, compactUp, freeSpot, moveInReadingOrder, orientationFor, overlaps, pageLayout, placeWithFallback, placeWithPush, portraitSize, readingOrder } from "./grid";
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
  it("lets pushed widgets rise into the room the mover left", () => {
    const row = new Map([
      ["a", r(0, 0, 4, 2)],
      ["b", r(4, 0, 4, 2)],
      ["c", r(0, 2, 12, 2)],
    ]);
    // b takes a's place: a goes below it and c below a.
    const next = placeWithPush(row, "b", r(0, 0, 4, 2), 6);
    expect(next?.get("a")).toEqual(r(0, 2, 4, 2));
    expect(next?.get("c")).toEqual(r(0, 4, 12, 2));
    const tall = new Map([
      ["a", r(0, 0, 6, 4)],
      ["b", r(6, 0, 6, 2)],
      ["c", r(6, 2, 6, 2)],
    ]);
    // Move a down by one row: b is not covered; nothing changes but a.
    expect(placeWithPush(tall, "a", r(0, 1, 6, 4), 6)?.get("b")).toEqual(r(6, 0, 6, 2));
    // Move c up over b: b is pushed below c, then rises back to fill c's old place.
    const swapped = placeWithPush(tall, "c", r(6, 0, 6, 2), 4);
    expect(swapped?.get("b")).toEqual(r(6, 2, 6, 2));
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

describe("placement fallback", () => {
  it("swaps with the covered widget when pushing would overflow", () => {
    const layout = new Map([["a", r(0, 0, 2, 2)], ["b", r(2, 0, 2, 2)]]);
    const target = r(2, 0, 2, 2);
    expect(placeWithPush(layout, "a", target, 2)).toBeNull();
    expect(placeWithFallback(layout, "a", target, 4, 2)).toEqual(new Map([
      ["a", r(2, 0, 2, 2)],
      ["b", r(0, 0, 2, 2)],
    ]));
    expect(layout.get("a")).toEqual(r(0, 0, 2, 2));
  });

  it("breaks nearest-place ties in reading order when a swap would overlap", () => {
    const layout = new Map([
      ["a", r(0, 0, 1, 1)],
      ["b", r(2, 2, 2, 1)],
      ["c", r(1, 0, 1, 1)],
    ]);
    const target = r(2, 2, 1, 1);
    expect(placeWithPush(layout, "a", target, 3)).toBeNull();
    expect(placeWithFallback(layout, "a", target, 5, 3)).toEqual(new Map([
      ["a", r(2, 1, 1, 1)],
      ["b", r(2, 2, 2, 1)],
      ["c", r(1, 0, 1, 1)],
    ]));
  });

  it("leaves a full page unchanged when a new widget will not fit at its size", () => {
    const layout = new Map([["a", r(0, 0, 4, 2)]]);
    expect(placeWithFallback(layout, "new", r(0, 0, 1, 1), 4, 2)).toBeNull();
    expect(layout.size).toBe(1);
  });
});

describe("moving in reading order", () => {
  it("finds room by leaving a gap when the leftmost positions block a later widget", () => {
    const layout = new Map([
      ["large", r(0, 0, 6, 6)],
      ["a", r(7, 0, 2, 2)],
      ["b", r(9, 0, 3, 3)],
      ["c", r(7, 2, 2, 4)],
    ]);
    const next = moveInReadingOrder(layout, "c", -1, 12, 6);
    expect(next && readingOrder(next)).toEqual(["large", "a", "c", "b"]);
    expect(next?.get("c")).toEqual(r(9, 0, 2, 4));
    expect(next?.get("b")).toEqual(r(6, 2, 3, 3));
  });
});

describe("portrait", () => {
  it("keeps each widget's shape on six columns", () => {
    expect(portraitSize(r(0, 0, 8, 3))).toEqual({ w: 6, h: 2 });
    expect(portraitSize(r(0, 0, 4, 3))).toEqual({ w: 3, h: 2 });
    expect(portraitSize(r(0, 0, 2, 2))).toEqual({ w: 2, h: 2 });
  });
  it("makes middling widgets full width on narrow phones", () => {
    expect(portraitSize(r(0, 0, 4, 3), true)).toEqual({ w: 6, h: 5 });
    expect(portraitSize(r(0, 0, 2, 2), true)).toEqual({ w: 3, h: 3 });
  });
  it("never places a widget above the one before it", () => {
    const placed = autoPortrait([
      { id: "a", landscape: r(0, 0, 4, 3) },
      { id: "b", landscape: r(4, 0, 8, 3) },
      { id: "c", landscape: r(8, 3, 2, 2) },
    ]);
    expect(placed.get("b")?.y).toBe(2);
    expect(placed.get("c")?.y).toBeGreaterThanOrEqual(2);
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
