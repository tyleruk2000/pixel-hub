import { describe, expect, it } from "vitest";
import type { PixelEvent } from "../api/types";
import { parseEventMessage, reduceEvents, MAX_EVENTS } from "./events";
import { formatBytes, formatDuration } from "./format";
import { guessLayout, sizeError, totalSize } from "./geometry";
import { DEFAULT_KIOSK, displayUrl } from "./kiosk";
import { addItem, cycleSeconds, moveItem, removeItem, setDuration } from "./playlist";

function event(id: number, message = `e${id}`): PixelEvent {
  return { id, at: "2026-11-28T12:00:00Z", kind: "settings.changed", level: "info", message, app: null, repeats: 1 };
}

describe("events", () => {
  it("parses messages defensively", () => {
    expect(parseEventMessage("nope")).toBeNull();
    expect(parseEventMessage('{"type":"event","event":{"id":"x"}}')).toBeNull();
    expect(parseEventMessage(JSON.stringify({ type: "snapshot", events: [event(1), { bad: true }] }))).toEqual({
      type: "snapshot",
      events: [event(1)],
    });
  });

  it("keeps newest first, upserts by id and stays bounded", () => {
    let list = reduceEvents([], { type: "snapshot", events: [event(1), event(3), event(2)] });
    expect(list.map((e) => e.id)).toEqual([3, 2, 1]);
    list = reduceEvents(list, { type: "event", event: { ...event(3, "again"), repeats: 2 } });
    expect(list.map((e) => [e.id, e.repeats])).toEqual([
      [3, 2],
      [2, 1],
      [1, 1],
    ]);
    const many = Array.from({ length: MAX_EVENTS + 5 }, (_, i) => event(i));
    expect(reduceEvents([], { type: "snapshot", events: many })).toHaveLength(MAX_EVENTS);
  });
});

describe("playlist", () => {
  const items = [
    { app: "clock", duration_s: null },
    { app: "testpattern", duration_s: 5 },
  ];

  it("moves, removes, adds and sets durations", () => {
    expect(moveItem(items, 1, -1).map((i) => i.app)).toEqual(["testpattern", "clock"]);
    expect(moveItem(items, 0, -1)).toBe(items);
    expect(moveItem(items, 1, 1)).toBe(items);
    expect(removeItem(items, 0).map((i) => i.app)).toEqual(["testpattern"]);
    expect(addItem(items, "clock")).toHaveLength(3);
    expect(setDuration(items, 0, 30)[0]?.duration_s).toBe(30);
    expect(cycleSeconds(items, 20)).toBe(25);
  });
});

describe("geometry", () => {
  it("converts between panels and total size", () => {
    expect(totalSize({ panelWidth: 64, panelHeight: 64, chain: 2, rows: 1 })).toEqual({ width: 128, height: 64 });
    expect(guessLayout(128, 64)).toEqual({ panelWidth: 64, panelHeight: 64, chain: 2, rows: 1 });
    expect(guessLayout(64, 32)).toEqual({ panelWidth: 32, panelHeight: 32, chain: 2, rows: 1 });
    expect(guessLayout(100, 50)).toEqual({ panelWidth: 50, panelHeight: 50, chain: 2, rows: 1 });
    expect(guessLayout(100, 40)).toEqual({ panelWidth: 100, panelHeight: 40, chain: 1, rows: 1 });
  });

  it("validates sizes", () => {
    expect(sizeError(128, 64)).toBeNull();
    expect(sizeError(4, 64)).toMatch(/Width/);
    expect(sizeError(64, 1024)).toMatch(/Height/);
    expect(sizeError(64.5, 64)).toMatch(/whole/);
  });
});

describe("kiosk URLs", () => {
  it("builds display links", () => {
    expect(displayUrl("http://pi:8080", DEFAULT_KIOSK)).toBe("http://pi:8080/display/matrix?controls=0");
    const spec = { app: "clock", options: { ...DEFAULT_KIOSK.options, glow: true, zoom: 8 as const } };
    expect(displayUrl("http://pi:8080", spec)).toBe("http://pi:8080/display/clock?zoom=8&glow=1&controls=0");
  });
});

describe("format", () => {
  it("formats bytes and durations", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(61_000_000)).toBe("61.0 MB");
    expect(formatBytes(512_000_000)).toBe("512 MB");
    expect(formatDuration(42)).toBe("42 s");
    expect(formatDuration(3 * 3600 + 7 * 60)).toBe("3 h 07 min");
    expect(formatDuration(2 * 86400 + 4 * 3600)).toBe("2 d 04 h");
  });
});
