import { describe, expect, it } from "vitest";
import { freshness } from "./freshness";
import type { SourceState } from "./stream";

const NOW = Date.parse("2026-11-29T10:00:00Z");
const source = (meta: SourceState["meta"]): SourceState => ({ rev: 1, state: {}, meta });

describe("freshness", () => {
  it("marks fresh data live and simulated data SIM", () => {
    expect(freshness(source({ health: "ok", data: "ok" }), "live", NOW, NOW, true).mark).toBe("live");
    const sim = freshness(source({ health: "ok", data: "ok", simulated: true }), "live", NOW, NOW, true);
    expect(sim.mark).toBe("sim");
    expect(sim.chips).toEqual([{ tone: "sim", text: "SIM" }]);
  });
  it("never shows stale data as live, and says how old it is", () => {
    const stale = freshness(source({ health: "ok", data: "stale", fetched_at: "2026-11-29T09:46:00Z" }), "live", NOW, NOW, true);
    expect(stale.mark).toBe("stale");
    expect(stale.chips[0]).toEqual({ tone: "stale", text: "STALE 14M" });
  });
  it("marks everything offline when the link is lost", () => {
    const lost = freshness(source({ health: "ok", data: "ok" }), "lost", NOW, NOW - 125_000, true);
    expect(lost.mark).toBe("lost");
    expect(lost.chips[0]?.text).toBe("OFFLINE 2M");
  });
  it("leaves widgets without an app alone", () => {
    expect(freshness(undefined, "lost", NOW, null, false)).toEqual({ mark: "none", chips: [] });
  });
});
