import { describe, expect, it } from "vitest";
import { isPlainBitmap, ledGeometry, panelBoundaries } from "./led";

describe("ledGeometry", () => {
  it("leaves a dark pitch gap proportional to the cell", () => {
    expect(ledGeometry(10, "square", true)).toMatchObject({ gap: 2, inset: 1, size: 8 });
    expect(ledGeometry(16, "round", true)).toMatchObject({ gap: 4, inset: 2, size: 12, round: true, lens: true });
  });

  it("has no gap when disabled or when cells are too small to show one", () => {
    expect(ledGeometry(10, "square", false).gap).toBe(0);
    expect(ledGeometry(2, "square", true).gap).toBe(0);
    expect(ledGeometry(3, "square", true).gap).toBe(1);
  });

  it("falls back to square LEDs when a disc cannot be drawn", () => {
    expect(ledGeometry(3, "round", true).round).toBe(false);
    expect(ledGeometry(4, "round", true).round).toBe(true);
  });

  it("detects when the scaled bitmap alone is exact", () => {
    expect(isPlainBitmap(ledGeometry(1, "round", true))).toBe(true);
    expect(isPlainBitmap(ledGeometry(6, "square", false))).toBe(true);
    expect(isPlainBitmap(ledGeometry(6, "square", true))).toBe(false);
  });
});

describe("panelBoundaries", () => {
  it("marks each 64-pixel panel edge inside the gap", () => {
    const g = ledGeometry(10, "square", true); // gap 2: 1 px after each LED's cell start, 1 px tail
    expect(panelBoundaries(128, 64, g)).toEqual([[639, 641]]);
    expect(panelBoundaries(64, 64, g)).toEqual([]);
    expect(panelBoundaries(256, 64, g)).toHaveLength(3);
  });

  it("draws a one-pixel line when there is no gap", () => {
    expect(panelBoundaries(128, 64, ledGeometry(4, "square", false))).toEqual([[255, 256]]);
  });
});
