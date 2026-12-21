import { describe, expect, it } from "vitest";
import { fileTimestamp, formatAge } from "./format";

describe("formatAge", () => {
  it("formats seconds, minutes and hours", () => {
    expect(formatAge(-50)).toBe("0 s");
    expect(formatAge(12_900)).toBe("12 s");
    expect(formatAge(3 * 60_000 + 5_000)).toBe("3 min");
    expect(formatAge(2 * 3_600_000 + 5 * 60_000)).toBe("2 h 05 min");
  });
});

describe("fileTimestamp", () => {
  it("is sortable and file-name safe", () => {
    expect(fileTimestamp(new Date(2026, 10, 28, 9, 4, 5))).toBe("20261128-090405");
  });
});
