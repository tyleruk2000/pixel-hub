import { describe, expect, it } from "vitest";
import type { AppCategory, AppInfo, ProviderStatus } from "../api/types";
import { categoryCounts, groupApps, relative, summarise, validArt } from "./catalogue";

function app(id: string, category?: AppCategory, name = id): AppInfo {
  const base = { id, name, description: `${name} app`, icon: "app", version: "1.0.0", author: "", min_width: 8, min_height: 8 };
  return {
    id,
    manifest: category ? { ...base, category } : base,
    source: "builtin",
    config_schema: {},
    config: {},
    enabled: true,
    health: { status: "ok", message: null },
    running: false,
    active: false,
    renderable: true,
  };
}

function status(overrides: Partial<ProviderStatus>): ProviderStatus {
  return {
    key: "x",
    provider_id: "x",
    state: "ok",
    source: "example.com",
    subscribers: 1,
    stale: false,
    last_success: "2026-11-29T00:00:00Z",
    last_attempt: "2026-11-29T00:00:00Z",
    last_error: null,
    consecutive_failures: 0,
    next_attempt: null,
    ...overrides,
  };
}

const APPS = [app("clock", "utilities"), app("weather", "weather"), app("metar", "aviation", "Airport weather"), app("odd"), app("tp", "diagnostics")];

describe("catalogue grouping", () => {
  it("groups in catalogue order and puts unknown categories under Other", () => {
    expect(groupApps(APPS).map((s) => [s.category.id, s.apps.map((a) => a.id)])).toEqual([
      ["utilities", ["clock"]],
      ["weather", ["weather"]],
      ["aviation", ["metar"]],
      ["other", ["odd"]],
      ["diagnostics", ["tp"]],
    ]);
  });

  it("filters by category and by text", () => {
    expect(groupApps(APPS, "aviation").flatMap((s) => s.apps.map((a) => a.id))).toEqual(["metar"]);
    expect(groupApps(APPS, "all", "AIRPORT").flatMap((s) => s.apps.map((a) => a.id))).toEqual(["metar"]);
    expect(groupApps(APPS, "sport")).toEqual([]);
  });

  it("counts only categories that have apps", () => {
    expect(categoryCounts(APPS).map((c) => [c.category.id, c.count])).toEqual([
      ["utilities", 1],
      ["weather", 1],
      ["aviation", 1],
      ["other", 1],
      ["diagnostics", 1],
    ]);
  });
});

describe("data summary", () => {
  it("is null without providers", () => {
    expect(summarise(undefined)).toBeNull();
    expect(summarise([])).toBeNull();
  });

  it("takes the worst state and flags simulation", () => {
    const summary = summarise([status({}), status({ state: "error", last_error: "HTTP 503", source: "simulated" })]);
    expect(summary).toMatchObject({ tone: "error", label: "Fetch failing", simulated: true, error: "HTTP 503" });
    expect(summarise([status({ state: "idle", stale: true })])?.tone).toBe("stale");
    expect(summarise([status({ state: "pending", last_success: null })])?.lastSuccess).toBeNull();
  });

  it("formats relative times", () => {
    const now = Date.parse("2026-11-29T01:00:00Z");
    expect(relative("2026-11-29T00:46:00Z", now)).toBe("14 min ago");
    expect(relative("2026-11-29T01:10:00Z", now)).toBe("in 10 min");
    expect(relative("2026-11-28T21:00:00Z", now)).toBe("4 h ago");
    expect(relative(null, now)).toBe("—");
  });
});

describe("icon art", () => {
  it("accepts 7×7 pictograms only", () => {
    const ok = ["#######", "#.....#", "#.....#", "#.....#", "#.....#", "#.....#", "#######"];
    expect(validArt(ok)).toBe(ok);
    expect(validArt(ok.slice(1))).toBeNull();
    expect(validArt([...ok.slice(1), "#x#####"])).toBeNull();
    expect(validArt(null)).toBeNull();
  });
});
