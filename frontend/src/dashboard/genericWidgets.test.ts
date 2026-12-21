import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { chartData, listData, meterData } from "./genericAdapters";
import type { Options, Widget } from "./model";
import { Tile } from "./runtime/Tile";

const state = {
  stats: { score: 0, progress: 132.5 },
  points: [{ val: -25 }, { val: 0 }, {}, { val: 37.8 }, { val: "48" }],
  rows: [
    { name: "Greenhouse", reading: 0, connection: "online" },
    { name: "Shed", connection: "offline" },
    { name: "Workshop", reading: false, connection: "Reconnecting" },
    {},
  ],
};

function tile(type: string, options: Options, data: unknown = state) {
  const widget: Widget = { id: "w1", type, app: "example", options, landscape: { x: 0, y: 0, w: 6, h: 4 } };
  return renderToStaticMarkup(createElement(Tile, {
    widget, source: { rev: 1, state: data, meta: { health: "ok", simulated: true } }, inherited: {}, lastSeen: null,
  }));
}

describe("generic dashboard adapters", () => {
  it("shows the actual finite numeric value and clamps only the meter fill", () => {
    expect(meterData(state, { path: "stats.score", min: -50, max: 50 })).toEqual({ value: 0, min: -50, max: 50, fraction: 0.5 });
    expect(meterData(state, { path: "stats.progress" })).toEqual({ value: 132.5, min: 0, max: 100, fraction: 1 });
    expect(meterData(state, { path: "stats.score", min: 2, max: 1 })).toBeNull();
    expect(meterData({ score: Infinity }, { path: "score" })).toBeNull();
    expect(meterData({ score: "0" }, { path: "score" })).toBeNull();
    expect(meterData({ score: 0 }, { path: "score", min: -Number.MAX_VALUE, max: Number.MAX_VALUE })?.fraction).toBe(0.5);
    expect(meterData(Object.create({ score: 0 }), { path: "score" })).toBeNull();
  });

  it("keeps sparse samples as gaps, honors bounds and caps the sample count", () => {
    const options = { path: "points", value_path: "val" };
    const chart = chartData(state, options);
    expect(chart?.values).toEqual([-25, 0, null, 37.8, null]);
    expect(chart?.latest).toBeNull();
    expect(chart).toMatchObject({ min: -25, max: 37.8 });
    expect(chartData(state, { ...options, min: -50, max: 80 })).toMatchObject({ min: -50, max: 80 });
    expect(chartData({ points: Array.from({ length: 1000 }, (_, i) => i) }, { path: "points", limit: 1000 })?.values)
      .toEqual(Array.from({ length: 120 }, (_, i) => i + 880));
    expect(chartData({ points: [null, NaN, "4"] }, { path: "points" })).toBeNull();
    expect(chartData({ points: [8, 10] }, { path: "points", view: "bar" })).toMatchObject({ min: 0, max: 10 });
  });

  it("bounds the list, retains zero and false, and leaves missing or unknown statuses alone", () => {
    const options = { path: "rows", label_path: "name", value_path: "reading", status_path: "connection" };
    expect(listData(state, options)).toEqual([
      { index: 0, label: "Greenhouse", value: 0, status: { text: "online", tone: "good" } },
      { index: 1, label: "Shed", value: null, status: { text: "offline", tone: "bad" } },
      { index: 2, label: "Workshop", value: false, status: { text: "Reconnecting", tone: "neutral" } },
    ]);
    expect(listData({ rows: Array.from({ length: 150 }, () => "ok") }, { path: "rows", limit: 200 })).toHaveLength(24);
    expect(listData({ rows: [{}] }, { path: "rows" })).toEqual([]);
  });
});

describe("generic dashboard widgets", () => {
  it.each(["gauge", "progress"])("renders an accessible %s with units and the shared SIM indicator", (type) => {
    const markup = tile(type, { path: "stats.progress", unit: "kW", decimals: 1, label: "Output" });
    expect(markup).toContain('aria-valuenow="100"');
    expect(markup).toContain('aria-valuetext="132.5 kW"');
    expect(markup).toContain("Output");
    expect(markup).toContain('data-tone="sim">SIM');
    expect(tile(type, { path: "unknown" })).toContain(">--<");
  });

  it("renders a table or list with meaningful status text", () => {
    const options = { path: "rows", label_path: "name", value_path: "reading", status_path: "connection" };
    const table = tile("data.list", options);
    expect(table).toContain("<table");
    expect(table).toContain('data-tone="bad"');
    expect(table).toContain("offline");
    expect(table).toContain(">--<");
    expect(tile("data.list", { ...options, view: "list" })).toContain("<ul");
  });

  it.each(["line", "area", "bar"])("draws a %s chart without constructing samples for gaps", (view) => {
    const chart = tile("data.chart", { path: "points", value_path: "val", view, unit: "kW" });
    expect(chart).toContain('role="img"');
    expect(chart).toContain("3 readings");
    expect(chart).toContain(">--<");
    expect(chart).not.toContain("NaN");
  });
});
