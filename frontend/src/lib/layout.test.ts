import { describe, expect, it } from "vitest";
import { computeLayout, fitCell, MAX_ZOOM, stepZoom } from "./layout";

const base = { columns: 128, rows: 64, devicePixelRatio: 1 } as const;

describe("fitCell", () => {
  it("picks the largest integer cell that fits both axes", () => {
    expect(fitCell(1920, 1080, 128, 64)).toBe(15);
    expect(fitCell(1024, 768, 128, 64)).toBe(8);
    expect(fitCell(1000, 200, 128, 64)).toBe(3);
  });

  it("never returns less than one device pixel per LED", () => {
    expect(fitCell(50, 20, 128, 64)).toBe(1);
  });
});

describe("computeLayout", () => {
  it("centres a fitted matrix, letterboxed, on whole device pixels", () => {
    const layout = computeLayout({ ...base, viewportWidth: 1920, viewportHeight: 1080, zoom: "fit" });
    expect(layout).toMatchObject({ cell: 15, width: 1920, height: 960, offsetX: 0, offsetY: 60, cssZoom: 15 });
  });

  it("works in device pixels on high-DPI screens", () => {
    // iPad: 1024×768 CSS at 2× → 2048×1536 device pixels.
    const layout = computeLayout({ ...base, devicePixelRatio: 2, viewportWidth: 2048, viewportHeight: 1536, zoom: "fit" });
    expect(layout.cell).toBe(16);
    expect(layout.cssWidth).toBe(1024);
    expect(layout.cssZoom).toBe(8);
    expect(layout.offsetY).toBe((1536 - 1024) / 2 / 2);
  });

  it("keeps cells integral at fractional device pixel ratios", () => {
    const layout = computeLayout({ ...base, devicePixelRatio: 1.25, viewportWidth: 1600, viewportHeight: 900, zoom: "fit" });
    expect(Number.isInteger(layout.cell)).toBe(true);
    expect(layout.cell).toBe(12);
    // Offsets land on device pixels even though CSS pixels are fractional.
    expect(layout.offsetX * 1.25).toBeCloseTo(32, 9);
    expect(layout.offsetY * 1.25).toBeCloseTo(66, 9);
  });

  it("uses a fixed CSS zoom converted to whole device pixels", () => {
    expect(computeLayout({ ...base, viewportWidth: 800, viewportHeight: 600, zoom: 4 }).cell).toBe(4);
    expect(computeLayout({ ...base, devicePixelRatio: 2, viewportWidth: 800, viewportHeight: 600, zoom: 4 }).cell).toBe(8);
    expect(computeLayout({ ...base, devicePixelRatio: 1.5, viewportWidth: 800, viewportHeight: 600, zoom: 3 }).cell).toBe(5);
  });

  it("pins an oversized matrix to the top-left so it can scroll", () => {
    const layout = computeLayout({ ...base, viewportWidth: 800, viewportHeight: 600, zoom: 10 });
    expect(layout.width).toBe(1280);
    expect(layout.offsetX).toBe(0);
    expect(layout.offsetY).toBe(0);
  });

  it("treats a missing device pixel ratio as 1", () => {
    expect(computeLayout({ ...base, devicePixelRatio: 0, viewportWidth: 256, viewportHeight: 128, zoom: "fit" }).cell).toBe(2);
  });
});

describe("stepZoom", () => {
  it("steps to the next whole CSS zoom from a fractional fit", () => {
    expect(stepZoom(7.5, 1)).toBe(8);
    expect(stepZoom(7.5, -1)).toBe(7);
    expect(stepZoom(8, 1)).toBe(9);
    expect(stepZoom(8, -1)).toBe(7);
  });

  it("stays within bounds", () => {
    expect(stepZoom(1, -1)).toBe(1);
    expect(stepZoom(MAX_ZOOM, 1)).toBe(MAX_ZOOM);
  });
});
