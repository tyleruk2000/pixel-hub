import { describe, expect, it } from "vitest";
import { backoffDelay, DEFAULT_BACKOFF } from "./backoff";

describe("backoffDelay", () => {
  it("doubles the ceiling per attempt and spreads over its upper half", () => {
    expect(backoffDelay(0, () => 0)).toBe(250);
    expect(backoffDelay(0, () => 1)).toBe(500);
    expect(backoffDelay(1, () => 1)).toBe(1000);
    expect(backoffDelay(3, () => 0.5)).toBe(3000);
  });

  it("caps at about ten seconds", () => {
    expect(backoffDelay(5, () => 1)).toBe(DEFAULT_BACKOFF.capMs);
    expect(backoffDelay(50, () => 1)).toBe(DEFAULT_BACKOFF.capMs);
    expect(backoffDelay(50, () => 0)).toBe(DEFAULT_BACKOFF.capMs / 2);
  });

  it("is never instant and never exceeds the cap", () => {
    for (let attempt = 0; attempt < 20; attempt++) {
      const d = backoffDelay(attempt);
      expect(d).toBeGreaterThan(0);
      expect(d).toBeLessThanOrEqual(DEFAULT_BACKOFF.capMs);
    }
  });

  it("treats negative or fractional attempts sanely", () => {
    expect(backoffDelay(-2, () => 1)).toBe(500);
    expect(backoffDelay(1.7, () => 1)).toBe(1000);
  });
});
