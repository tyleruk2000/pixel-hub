import { describe, expect, it } from "vitest";
import type { TilesConfig } from "../api/integrations";
import {
  addPage,
  ago,
  configProblems,
  curlExample,
  isPrivateHost,
  move,
  newSource,
  newTile,
  ringFraction,
  shortTopic,
  sourceId,
  tileProblems,
  toTilesConfig,
  updateTile,
  webhookUrl,
} from "./integrations";

describe("toTilesConfig", () => {
  it("fills defaults the server omits and drops junk", () => {
    const config = toTilesConfig({
      pages: [{ title: "Energy", tiles: [{ source: { kind: "homeassistant", entity_id: "sensor.x" }, kind: "gauge", thresholds: { alert: 5 } }, "junk"] }],
    });
    expect(config.page_seconds).toBe(10);
    const [tile, junk] = config.pages[0]?.tiles ?? [];
    expect(tile?.kind).toBe("gauge");
    expect(tile?.expression).toBe("state");
    expect(tile?.thresholds).toEqual({ warn: null, alert: 5, direction: "above", emit_event: false });
    expect(junk?.source).toEqual({ kind: "mqtt", topic: "" });
    expect(toTilesConfig(null)).toEqual({ page_seconds: 10, pages: [] });
  });
});

describe("progress rings", () => {
  it("keeps the ring kind and clamps the arc independently of the value", () => {
    const config = toTilesConfig({ pages: [{ tiles: [{ kind: "ring", min: 10, max: 90 }] }] });
    const tile = config.pages[0]?.tiles[0];
    expect(tile?.kind).toBe("ring");
    if (!tile) throw new Error("Missing tile");
    expect(ringFraction(tile, "30")).toBe(0.25);
    expect(ringFraction(tile, -9)).toBe(0);
    expect(ringFraction(tile, 110)).toBe(1);
    for (const value of [true, null, "", " ", "0xff", "offline", Infinity, {}]) {
      expect(ringFraction(tile, value)).toBeNull();
    }
    expect(ringFraction({ ...tile, max: 10 }, 12)).toBeNull();
  });
});

describe("tileProblems", () => {
  it("flags what the server would reject", () => {
    expect(tileProblems(newTile({ kind: "mqtt", topic: "a/#" })).source).toMatch(/no \+ or #/);
    expect(tileProblems(newTile({ kind: "mqtt", topic: "" })).source).toBe("Enter a topic.");
    expect(tileProblems(newTile({ kind: "homeassistant", entity_id: "Sensor" })).source).toMatch(/Pick an entity/);
    expect(tileProblems(newTile({ kind: "custom", source: "" })).source).toBe("Pick a custom source.");
    const ok = newTile({ kind: "mqtt", topic: "home/temp" });
    expect(tileProblems(ok)).toEqual({});
    expect(tileProblems({ ...ok, min: 5, max: 5 }).max).toBeDefined();
    expect(tileProblems({ ...ok, thresholds: { warn: 30, alert: 50, direction: "below", emit_event: false } }).thresholds).toMatch(/at or below/);
    expect(tileProblems({ ...ok, label: "x".repeat(17) }).label).toBeDefined();
  });

  it("counts empty pages and invalid tiles", () => {
    const tile = newTile({ kind: "mqtt", topic: "t" });
    const config = { page_seconds: 10, pages: [{ title: "A", tiles: [] }, { title: "B", tiles: [tile, { ...tile, max: -1 }] }] };
    expect(configProblems(config)).toBe(2);
  });
});

describe("editing helpers", () => {
  it("moves, updates and caps pages", () => {
    expect(move([1, 2, 3], 0, 2)).toEqual([2, 3, 1]);
    expect(move([1, 2, 3], 0, 5)).toEqual([1, 2, 3]);
    const tile = newTile({ kind: "mqtt", topic: "t" });
    let config: TilesConfig = { page_seconds: 10, pages: [{ title: "A", tiles: [tile] }] };
    config = updateTile(config, 0, 0, { ...tile, label: "Solar" });
    expect(config.pages[0]?.tiles[0]?.label).toBe("Solar");
    for (let i = 0; i < 10; i += 1) config = addPage(config, { title: `P${i}`, tiles: [] });
    expect(config.pages).toHaveLength(6);
  });

  it("makes unique source ids and sensible new sources", () => {
    expect(sourceId("Front Door!", [])).toBe("front-door");
    expect(sourceId("Front door", ["front-door", "front-door-2"])).toBe("front-door-3");
    expect(sourceId("☃", [])).toBe("source");
    const hook = newSource("webhook", "Door", []);
    expect(hook).toMatchObject({ kind: "webhook", id: "door", token_hash: "", remember_last: false });
    expect(newSource("rss", "News", [])).toMatchObject({ kind: "rss", interval_s: 900 });
    expect(newSource("push", "Build", [])).toEqual({
      kind: "push",
      id: "build",
      name: "Build",
      token_hash: "",
      stale_after_s: 3600,
      allow_notify: false,
      allow_control: false,
    });
  });
});

describe("webhooks and hosts", () => {
  it("builds URLs and a curl example", () => {
    expect(webhookUrl("http://pi:8080", "/api/hooks/door", "a b")).toBe("http://pi:8080/api/hooks/door?token=a%20b");
    expect(webhookUrl("http://pi:8080", "/api/hooks/door")).toBe("http://pi:8080/api/hooks/door");
    expect(curlExample("http://pi", "/api/hooks/x", "T")).toContain("X-PixelHub-Token: T");
  });

  it("recognises local addresses", () => {
    expect(isPrivateHost("http://192.168.1.4:8123")).toBe(true);
    expect(isPrivateHost("http://homeassistant.local:8123")).toBe(true);
    expect(isPrivateHost("http://172.20.0.2")).toBe(true);
    expect(isPrivateHost("http://nas")).toBe(true);
    expect(isPrivateHost("https://api.example.com")).toBe(false);
    expect(isPrivateHost("not a url")).toBe(false);
  });

  it("formats ages", () => {
    const now = Date.parse("2026-11-29T12:00:00Z");
    expect(ago(null, now)).toBe("never");
    expect(ago("2026-11-29T11:59:30Z", now)).toBe("30 s ago");
    expect(ago("2026-11-29T11:00:00Z", now)).toBe("1 h ago");
  });
});

describe("shortTopic", () => {
  it("keeps the distinguishing end of long topics", () => {
    expect(shortTopic("N/c0619ab12345/system/0/Dc/Pv/Power")).toBe("…/Dc/Pv/Power");
    expect(shortTopic("home/temp")).toBe("home/temp");
  });
});
