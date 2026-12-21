import { describe, expect, it } from "vitest";
import type { AutomationSettings, ScheduleRule } from "../api/types";
import { addPresets, readCreation, samples, sceneCreation, scheduleCreation, themeCreation } from "./CreationsModel";

const rule: ScheduleRule = {
  id: "private-rule", name: "Private appointment", start: "21:00", end: "01:00", enabled: true,
  days: ["fri", "sat"], target: { kind: "playlist", playlist: "private-list" }, sun: "night",
  start_date: "2026-09-01", end_date: "2026-10-01",
};
const settings: AutomationSettings = {
  rules: [rule], default: { kind: "app", app: "clock" }, triggers: [],
  playlists: [{ id: "private-list", name: "Private name", default_dwell_s: 20, items: [{ app: "clock", duration_s: null }] }],
  night: { enabled: false, brightness: null, app: null, start: "22:00", end: "06:00" },
  takeovers: { min_gap_s: 10 }, brightness: { enabled: false, points: [] },
};
const scene = { scene: "ocean", layer: "none", atmosphere: "clear", lighting: "day", clock: true };

describe("portable creations", () => {
  it("reads every curated example and exports only visual choices", () => {
    for (const item of samples) expect(readCreation(item).kind).toEqual(item.kind);
    const shared = sceneCreation({ ...scene, aircraft: true, panels: 3, weather: true, latitude: 42, secret: "PRIVATE" });
    expect(shared).toEqual({ format: "pixelhub-creation", version: 1, kind: "scene", style: scene });
    expect(readCreation(themeCreation("amber"))).toEqual(themeCreation("amber"));
  });

  it("rejects unknown keys and any unsupported settings", () => {
    for (const item of [
      null, [], {}, { ...themeCreation("mint"), version: 2 }, { ...themeCreation("blueprint"), theme: "__proto__" },
      { ...sceneCreation(scene), url: "https://example.org" }, { ...sceneCreation(scene), style: { ...scene, aircraft: true } },
      { ...sceneCreation(scene), style: { ...scene, scene: "../private" } },
    ]) expect(() => readCreation(item)).toThrow();
  });

  it("rebuilds shared rotations locally without overwriting active rules or exporting names", () => {
    const schedule = scheduleCreation(settings, [rule, rule, { ...rule, target: { kind: "app", app: "clock" } }]);
    expect(JSON.stringify(schedule)).not.toMatch(/private/i);
    if (schedule.kind !== "schedule") throw new Error();
    const imported = addPresets(settings, schedule.slots, new Set(["clock"]));
    expect(imported.rules).toBe(settings.rules);
    expect(imported.playlists).toHaveLength(2);
    expect(imported.playlists[1]?.items).toEqual([{ app: "clock", duration_s: 20 }]);
    expect(imported.presets?.[0]?.target).toEqual({ kind: "playlist", playlist: imported.playlists[1]?.id });
    expect(imported.presets?.[2]).toMatchObject({ days: rule.days, target: settings.default, sun: "night", start_date: "2026-09-01" });
    expect(() => addPresets(settings, schedule.slots, new Set())).toThrow(/built-in/);
    expect(() => addPresets({ ...settings, presets: Array<ScheduleRule>(50).fill(rule) }, schedule.slots, new Set(["clock"]))).toThrow(/room/);
  });

  it("rejects invalid rules, date ranges, references and durations", () => {
    expect(() => scheduleCreation(settings, [])).toThrow();
    expect(() => scheduleCreation({ ...settings, playlists: [] }, [rule])).toThrow();
    const source = scheduleCreation(settings, [rule]);
    if (source.kind !== "schedule") throw new Error();
    for (const patch of [
      { enabled: 1 }, { days: ["fri", "fri"] }, { items: [] }, { days: ["weekend"] }, { start: "12:65" },
      { start_date: "2026-02-30" }, { end_date: "2024-01-01" }, { priority: 1 }, { items: [{ app: "clock", duration_s: 1 }] },
      { items: [{ app: "clock", duration_s: null, token: "bad" }] },
    ]) expect(() => readCreation({ ...source, slots: [{ ...source.slots[0], ...patch }] })).toThrow();
  });
});
