import { describe, expect, it } from "vitest";
import type { Bridge } from "../api/simbridge";
import { bridgeSummary, formatAge, simName } from "./simbridge";

const base: Bridge = {
  id: "b0123abcd",
  name: "Gaming PC",
  created_at: "2026-11-29T12:00:00Z",
  connected: false,
  transport: null,
  address: null,
  bridge_version: null,
  last_message_at: null,
  last_message_age_s: null,
  accepted: 0,
  dropped: 0,
  invalid: 0,
  last_error: null,
  sims: [],
};

describe("bridgeSummary", () => {
  it("explains a bridge that never connected", () => {
    expect(bridgeSummary(base)).toMatchObject({ tone: "off", label: "Never connected" });
  });
  it("names the running simulator", () => {
    const live = { ...base, connected: true, last_message_age_s: 0.2, sims: [{ sim: "iracing", running: true, version: null, last_message_at: null }] };
    expect(bridgeSummary(live)).toEqual({ tone: "ok", label: "Connected", detail: "Reading iRacing" });
  });
  it("waits for a simulator while connected", () => {
    expect(bridgeSummary({ ...base, connected: true, last_message_age_s: 1 }).tone).toBe("degraded");
  });
  it("says how long ago it was heard", () => {
    expect(bridgeSummary({ ...base, last_message_age_s: 7200 }).detail).toBe("Last message 2 h ago");
  });
});

describe("formatAge", () => {
  it("scales units", () => {
    expect([formatAge(5), formatAge(120), formatAge(7200), formatAge(400000)]).toEqual(["5 s", "2 min", "2 h", "5 days"]);
  });
  it("names sims", () => {
    expect(simName("msfs")).toBe("Microsoft Flight Simulator");
  });
});
