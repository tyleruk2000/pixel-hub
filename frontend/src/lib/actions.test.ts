import { describe, expect, it } from "vitest";
import type { AppActionInfo, AppInfo } from "../api/types";
import { actionGlyph, afterAction, offeredActions } from "./actions";

const action = (id: string, available: boolean, icon: string | null = null): AppActionInfo => ({ id, label: id, icon, input: null, available });

describe("app actions", () => {
  it("offers only available actions of enabled apps, in order", () => {
    const actions = [action("start", true), action("pause", false), action("reset", true)];
    expect(offeredActions({ enabled: true, actions }).map((a) => a.id)).toEqual(["start", "reset"]);
    expect(offeredActions({ enabled: false, actions })).toEqual([]);
    expect(offeredActions({ enabled: true })).toEqual([]);
  });

  it("maps known icons to glyphs and ignores others", () => {
    expect(actionGlyph("play")).toBe("▶");
    expect(actionGlyph("rocket")).toBeNull();
    expect(actionGlyph(null)).toBeNull();
  });

  it("takes availability and running state from an action's result", () => {
    const app = { id: "timers", enabled: true, running: false, actions: [action("start", true)] } as unknown as AppInfo;
    const next = afterAction(app, { app: "timers", action: "start", running: true, state: {}, actions: [action("start", false), action("pause", true)] });
    expect(next.running).toBe(true);
    expect(offeredActions(next).map((a) => a.id)).toEqual(["pause"]);
  });
});
