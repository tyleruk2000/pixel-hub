import { describe, expect, it } from "vitest";
import { EMPTY_SNAPSHOT, reduce, streamUrl } from "./stream";

describe("dashboard stream", () => {
  it("builds the socket address with the display link", () => {
    expect(streamUrl({ protocol: "https:", host: "hub:8443" }, { id: "db_abc123", token: "phdl_x" })).toBe("wss://hub:8443/ws/dashboard?id=db_abc123&token=phdl_x");
    expect(streamUrl({ protocol: "http:", host: "hub" }, { id: null })).toBe("ws://hub/ws/dashboard?id=preview");
  });
  it("keeps the newest state per source and the server clock offset", () => {
    let s = reduce(
      EMPTY_SNAPSHOT,
      { type: "hello", dashboard: null, access: null, server_time: "2026-11-28T09:41:27Z", timezone: "Europe/London", hour_format: 24, units: "metric" },
      Date.parse("2026-11-28T09:41:17Z"),
    );
    expect(s.offsetMs).toBe(10_000);
    expect(s.link).toBe("live");
    s = reduce(s, { type: "state", source: "weather", rev: 1, state: { a: 1 }, meta: { health: "ok" } }, 0);
    s = reduce(s, { type: "state", source: "weather", rev: 2, state: { a: 2 }, meta: { health: "ok" } }, 0);
    expect(s.sources.get("weather")?.state).toEqual({ a: 2 });
  });
});
