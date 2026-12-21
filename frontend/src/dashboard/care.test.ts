import { describe, expect, it } from "vitest";
import { driftOffset, nightPosition, shouldDim } from "./care";

describe("burn-in drift", () => {
  it("steps every two minutes through nine places and repeats", () => {
    const at = (minute: number) => driftOffset(minute * 60_000, 3);
    expect(at(0)).toEqual({ x: 0, y: 0 });
    expect(at(1.9)).toEqual({ x: 0, y: 0 });
    expect(at(2)).toEqual({ x: 3, y: 0 });
    const seen = new Set(Array.from({ length: 9 }, (_, i) => JSON.stringify(at(i * 2))));
    expect(seen.size).toBe(9);
    expect(at(18)).toEqual(at(0));
  });
  it("never moves more than the amplitude", () => {
    for (let m = 0; m < 60; m += 1) {
      const { x, y } = driftOffset(m * 60_000, 4);
      expect(Math.max(Math.abs(x), Math.abs(y))).toBeLessThanOrEqual(4);
    }
  });
});

describe("night clock and dimming", () => {
  it("keeps the night clock inside the screen and moves it slowly", () => {
    const a = nightPosition(0);
    const b = nightPosition(30 * 1000);
    const c = nightPosition(10 * 60_000);
    expect(a).toEqual(b);
    expect(c).not.toEqual(a);
    for (const p of [a, c]) for (const v of [p.x, p.y]) expect(v >= 0 && v <= 1).toBe(true);
  });
  it("dims only after the idle time, never when off", () => {
    expect(shouldDim(0, 4 * 60_000, 5)).toBe(false);
    expect(shouldDim(0, 5 * 60_000, 5)).toBe(true);
    expect(shouldDim(0, 99 * 60_000, 0)).toBe(false);
  });
});
