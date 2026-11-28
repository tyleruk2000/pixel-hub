import { describe, expect, it } from "vitest";
import { DEFAULT_OPTIONS, parseOptions, parseStreamSize, serializeOptions } from "./options";

describe("parseOptions", () => {
  it("returns defaults for an empty query", () => {
    expect(parseOptions("")).toEqual(DEFAULT_OPTIONS);
  });

  it("reads every supported parameter", () => {
    expect(parseOptions("?zoom=6&glow=1&grid=true&led=square&gap=off&brightness=80&controls=0")).toEqual({
      zoom: 6,
      glow: true,
      grid: true,
      led: "square",
      gap: false,
      brightness: 80,
      controls: false,
    });
  });

  it("accepts zoom=fit case-insensitively", () => {
    expect(parseOptions("?zoom=FIT").zoom).toBe("fit");
  });

  it("clamps numbers and ignores junk", () => {
    expect(parseOptions("?zoom=500&brightness=250").zoom).toBe(64);
    expect(parseOptions("?brightness=250").brightness).toBe(100);
    expect(parseOptions("?zoom=0").zoom).toBe(1);
    expect(parseOptions("?zoom=-3&brightness=abc&led=hex&glow=maybe")).toEqual(DEFAULT_OPTIONS);
    expect(parseOptions("?zoom=2.5").zoom).toBe("fit");
  });
});

describe("serializeOptions", () => {
  it("omits defaults and keeps unrelated parameters", () => {
    expect(serializeOptions("?w=64&h=32", DEFAULT_OPTIONS)).toBe("?w=64&h=32");
    expect(serializeOptions("?glow=1", DEFAULT_OPTIONS)).toBe("");
  });

  it("writes non-default values", () => {
    const search = serializeOptions("", { ...DEFAULT_OPTIONS, glow: true, zoom: 4, controls: false, brightness: 70 });
    expect(new URLSearchParams(search)).toEqual(new URLSearchParams("zoom=4&glow=1&brightness=70&controls=0"));
  });

  it("round-trips through parseOptions", () => {
    const options = { ...DEFAULT_OPTIONS, led: "square", gap: false, grid: true, zoom: 12 } as const;
    expect(parseOptions(serializeOptions("", options))).toEqual(options);
  });
});

describe("parseStreamSize", () => {
  it("forwards valid w/h only", () => {
    expect(parseStreamSize("?w=64&h=32")).toEqual({ width: 64, height: 32 });
    expect(parseStreamSize("?w=abc")).toEqual({});
  });
});
