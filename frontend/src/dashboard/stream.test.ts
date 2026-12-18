import { describe, expect, it } from "vitest";
import type { Dashboard } from "./model";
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

  it("keeps a selected screen’s stable start page through a stream update", () => {
    const hello = {
      type: "hello", dashboard: null, access: null, start_page: "p2",
      server_time: "2026-11-28T09:41:27Z", timezone: "Europe/London", hour_format: 24, units: "metric",
    } as const;
    const initial = reduce(EMPTY_SNAPSHOT, hello, 0);
    expect(initial.hello?.start_page).toBe("p2");
    expect(reduce(initial, { ...hello, start_page: null }, 0).hello?.start_page).toBeNull();
  });

  it("drops old app states when reconnecting under a different grant", () => {
    const dashboard: Dashboard = {
      id: "db_abc123", name: "Home", updated_at: "2026-11-28T09:41:27Z", revision: 1,
      theme: "instrument", appearance: {}, access: "public", public_control: false,
      display: { rotate: false, dwell_s: 30, header: true, burn_in: { shift: false, dim_after_min: 0, night_screen: false } },
      pages: [{ id: "p1", name: "Today", rows: 4, portrait: "auto", widgets: [{
        id: "w1", type: "stack", options: {}, landscape: { x: 0, y: 0, w: 4, h: 3 },
        children: [{ id: "w1", type: "value", app: "diary", options: { path: "entries.0" } }],
      }] }],
    };
    const hello = {
      type: "hello", dashboard, server_time: dashboard.updated_at, timezone: null, hour_format: 24, units: "metric",
    } as const;
    const privateHello = { ...hello, access: { via: "token", control: false, signed_in: false } } as const;
    const connected = reduce(EMPTY_SNAPSHOT, privateHello, 0);
    const privateState = reduce(connected, { type: "state", source: "diary", rev: 1, state: { entries: ["private"] }, meta: { health: "ok" } }, 0);
    expect(reduce(privateState, privateHello, 0).sources.has("diary")).toBe(true);
    const downgraded = reduce(privateState, { ...hello, access: { via: "public", control: false, signed_in: false } }, 0);
    expect(downgraded.sources.size).toBe(0);
  });
});
