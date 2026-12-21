import { describe, expect, it } from "vitest";
import type { DisplayTarget } from "../api/types";
import {
  assignmentLabel,
  codeComplete,
  formatCode,
  gestureFrom,
  groupTargets,
  paperize,
  refreshDelayMs,
  resolutionLabel,
  screenLook,
  signalBars,
  STATUS_LAMP,
  toDisplayPixels,
} from "./devices";

function target(id: string, group: string, kind: DisplayTarget["kind"] = "virtual"): DisplayTarget {
  return { id, group, kind } as unknown as DisplayTarget;
}

describe("pairing codes", () => {
  it("formats what people type like the device shows it", () => {
    expect(formatCode("k7q")).toBe("K7Q");
    expect(formatCode("k7qm")).toBe("K7Q-M");
    expect(formatCode(" k7q - m4r ")).toBe("K7Q-M4R");
    expect(formatCode("K7QM4RXYZ")).toBe("K7Q-M4R");
    expect(formatCode("O0I1k7q")).toBe("K7Q"); // characters codes never use are dropped
  });

  it("knows when a code is complete", () => {
    expect(codeComplete("K7Q-M4R")).toBe(true);
    expect(codeComplete("K7Q-M4")).toBe(false);
  });
});

describe("gestures", () => {
  const at = (x: number, y: number, t: number) => ({ x, y, t });
  it("recognises taps, long presses and swipes with the protocol's defaults", () => {
    expect(gestureFrom(at(10.4, 20.6, 0), at(12, 22, 120))).toEqual({ kind: "tap", x: 10, y: 21 });
    expect(gestureFrom(at(10, 20, 0), at(10, 20, 700))).toEqual({ kind: "long_press", x: 10, y: 20 });
    expect(gestureFrom(at(10, 20, 0), at(10, 20, 450))).toBeNull();
    expect(gestureFrom(at(300, 100, 0), at(100, 110, 200))).toEqual({ kind: "swipe", direction: "left" });
    expect(gestureFrom(at(100, 100, 0), at(300, 90, 200))).toEqual({ kind: "swipe", direction: "right" });
    expect(gestureFrom(at(100, 300, 0), at(110, 100, 200))).toEqual({ kind: "swipe", direction: "up" });
    expect(gestureFrom(at(100, 100, 0), at(130, 100, 200))).toBeNull();
  });

  it("maps pointer positions to display pixels", () => {
    const rect = { left: 100, top: 50, width: 400, height: 136 };
    expect(toDisplayPixels(300, 118, rect, 792, 272)).toEqual({ x: 396, y: 136 });
    expect(toDisplayPixels(0, 0, rect, 792, 272)).toEqual({ x: 0, y: 0 });
    expect(toDisplayPixels(9999, 9999, rect, 792, 272)).toEqual({ x: 791, y: 271 });
  });
});

describe("labels and grouping", () => {
  it("has a lamp for every status", () => {
    expect(STATUS_LAMP.sleeping).toEqual({ label: "Sleeping", colour: "green", lit: false });
    expect(STATUS_LAMP.offline.colour).toBe("red");
  });

  it("reads signal strength as bars", () => {
    expect([null, -40, -60, -70, -80, -95].map(signalBars)).toEqual([0, 4, 3, 2, 1, 0]);
  });

  it("labels resolution and assignment", () => {
    const paper = { capabilities: { native_width: 792, native_height: 272 }, settings: { orientation: 90 } } as unknown as DisplayTarget;
    expect(resolutionLabel(paper)).toBe("792×272 (upright 272×792)");
    const name = (id: string) => id.toUpperCase();
    expect(assignmentLabel({ kind: "app", app: "clock" }, name, name)).toBe("CLOCK");
    expect(assignmentLabel({ kind: "playlist", playlist: "day" }, name, name)).toBe("Playlist: DAY");
    expect(assignmentLabel({ kind: "main" }, name, name)).toBe("Follows main");
    expect(assignmentLabel({ kind: "schedule" }, name, name)).toBe("Schedule");
  });

  it("groups targets with the main display first", () => {
    const groups = groupTargets([target("a", "Office"), target("main", "", "main"), target("b", "Hall"), target("c", "Office")]);
    expect(groups.map((g) => [g.group, g.targets.map((t) => t.id)])).toEqual([
      ["", ["main"]],
      ["Hall", ["b"]],
      ["Office", ["a", "c"]],
    ]);
  });

  it("chooses a look per technology", () => {
    expect(screenLook("eink")).toBe("paper");
    expect(screenLook("led_matrix")).toBe("led");
    expect(screenLook("lcd")).toBe("panel");
    expect(screenLook("amoled")).toBe("panel");
  });
});

describe("e-paper emulation", () => {
  it("maps black to ink and white to the page", () => {
    const out = paperize(new Uint8Array([0, 0, 0, 255, 255, 255]));
    expect(Array.from(out)).toEqual([32, 33, 36, 232, 228, 216]);
  });

  it("waits for the minimum refresh interval", () => {
    expect(refreshDelayMs(5, null, 1000)).toBe(0);
    expect(refreshDelayMs(5, 1000, 2000)).toBe(4000);
    expect(refreshDelayMs(5, 1000, 9000)).toBe(0);
  });
});
