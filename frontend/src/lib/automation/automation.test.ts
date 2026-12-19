import { describe, expect, it } from "vitest";
import type { AutomationSettings, BrightnessPoint, ScheduleRule, SchedulerStatus } from "../../api/types";
import { brightnessProfile, pointMinute } from "./brightness";
import { errorIndices, errorsUnder, newRule, playlistUsers, reduce, trainRule, uniqueId } from "./form";
import { describeWhy } from "./status";
import {
  describeDays,
  effectiveBlocks,
  formatMinutes,
  hiddenRules,
  overlapWarnings,
  overlaps,
  planWeek,
  ruleSpans,
  zonedTime,
  zonedWeekMinute,
} from "./timeline";

function rule(name: string, start: string, end: string, days: ScheduleRule["days"] = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], enabled = true): ScheduleRule {
  return { id: name.toLowerCase(), name, enabled, days, start, end, target: { kind: "app", app: "clock" } };
}

const SETTINGS: AutomationSettings = {
  playlists: [{ id: "default", name: "Default", default_dwell_s: 30, items: [] }],
  default: { kind: "playlist", playlist: "default" },
  rules: [],
  triggers: [],
  takeovers: { min_gap_s: 0 },
  night: { enabled: false, start: "23:00", end: "06:30", brightness: 15, app: null },
  brightness: { enabled: false, points: [{ at: "time", time: "07:00", offset_min: 0, brightness: 80 }] },
};

describe("timeline layout", () => {
  it("cuts overnight periods at midnight and wraps Sunday into Monday", () => {
    expect(ruleSpans(rule("Night", "23:00", "06:30", ["sun"]))).toEqual([
      { day: 6, start: 1380, end: 1440 },
      { day: 0, start: 0, end: 390 },
    ]);
    expect(ruleSpans(rule("Late", "22:00", "00:00", ["fri"]))).toEqual([{ day: 4, start: 1320, end: 1440 }]);
    expect(ruleSpans(rule("All", "00:00", "00:00", ["sat"]))).toEqual([{ day: 5, start: 0, end: 1440 }]);
  });

  it("gives each stretch to the first rule in the list", () => {
    const rules = [rule("Breakfast", "07:00", "08:00", ["mon"]), rule("Morning", "06:30", "08:30", ["mon"])];
    expect(effectiveBlocks(rules)).toEqual([
      { day: 0, start: 390, end: 420, rule: 1 },
      { day: 0, start: 420, end: 480, rule: 0 },
      { day: 0, start: 480, end: 510, rule: 1 },
    ]);
  });

  it("clips the weekday plan to daylight and lets a later rule fill the dark hours", () => {
    const solar: ScheduleRule = { ...rule("Day", "00:00", "00:00", ["mon"]), sun: "day" };
    const night = rule("Other", "00:00", "00:00", ["mon"]);
    const sun = { sunrise: 420, sunset: 960, polar: null };
    const apps = [{ id: "clock", enabled: true, renderable: true }];
    const settings = { ...SETTINGS, rules: [solar, night] };
    expect(planWeek(settings, apps, sun).days[0]).toEqual([
      { day: 0, start: 0, end: 420, rule: 1 },
      { day: 0, start: 420, end: 960, rule: 0 },
      { day: 0, start: 960, end: 1440, rule: 1 },
    ]);
    expect(planWeek(settings, apps, null).days[0]).toEqual([{ day: 0, start: 0, end: 1440, rule: 1 }]);
    expect(overlapWarnings([solar, { ...night, sun: "night" }], sun).size).toBe(0);
    expect(planWeek(settings, apps, { ...sun, polar: "day" }).days[0]?.[0]?.rule).toBe(0);
  });

  it("ignores disabled rules", () => {
    expect(effectiveBlocks([rule("Off", "07:00", "08:00", ["mon"], false)])).toEqual([]);
  });

  it("fills the day with playable rules and the default in first-match order", () => {
    const morning: ScheduleRule = { ...rule("Morning", "09:00", "12:00", ["mon"]), target: { kind: "playlist", playlist: "morning" } };
    const train: ScheduleRule = { ...rule("Train", "10:00", "11:00", ["mon"]), target: { kind: "app", app: "uk_rail" } };
    const empty: ScheduleRule = { ...rule("Empty", "08:00", "13:00", ["mon"]), target: SETTINGS.default };
    const settings: AutomationSettings = {
      ...SETTINGS,
      default: { kind: "app", app: "clock" },
      playlists: [...SETTINGS.playlists, { id: "morning", name: "Morning", default_dwell_s: 30, items: [{ app: "clock", duration_s: null }] }],
      rules: [empty, train, morning],
    };
    const apps = [
      { id: "clock", enabled: true, renderable: true },
      { id: "uk_rail", enabled: true, renderable: false },
    ];
    expect(planWeek(settings, apps).days[0]).toEqual([
      { day: 0, start: 0, end: 540, rule: null },
      { day: 0, start: 540, end: 720, rule: 2 },
      { day: 0, start: 720, end: 1440, rule: null },
    ]);
    const withTrains = planWeek(settings, [...apps.slice(0, 1), { id: "uk_rail", enabled: true, renderable: true }]);
    expect(withTrains.days[0]?.filter((block) => block.rule !== null)).toEqual([
      { day: 0, start: 540, end: 600, rule: 2 },
      { day: 0, start: 600, end: 660, rule: 1 },
      { day: 0, start: 660, end: 720, rule: 2 },
    ]);
    expect(withTrains.fallback).toEqual({ source: "default", target: { kind: "app", app: "clock" } });
  });

  it("fills an unavailable default with the first playable app, or the idle clock", () => {
    const apps = [
      { id: "weather", enabled: false, renderable: true },
      { id: "testpattern", enabled: true, renderable: true },
    ];
    expect(planWeek(SETTINGS, apps).fallback).toEqual({ source: "idle", target: { kind: "app", app: "testpattern" } });
    expect(planWeek(SETTINGS, []).fallback).toEqual({ source: "idle", target: { kind: "app", app: "clock" } });
  });

  it("carries Sunday into Monday and runs equal non-midnight endpoints for exactly 24 hours", () => {
    const settings = { ...SETTINGS, rules: [rule("Weekend", "10:00", "10:00", ["sun"])] };
    const { days } = planWeek(settings, [{ id: "clock", enabled: true, renderable: true }]);
    expect(days[6]).toEqual([{ day: 6, start: 0, end: 600, rule: null }, { day: 6, start: 600, end: 1440, rule: 0 }]);
    expect(days[0]).toEqual([{ day: 0, start: 0, end: 600, rule: 0 }, { day: 0, start: 600, end: 1440, rule: null }]);
  });

  it("finds overlaps and rules that never show", () => {
    const rules = [rule("Night", "22:00", "07:00"), rule("Early", "05:00", "06:00", ["mon"]), rule("Morning", "06:30", "09:00", ["mon"])];
    expect(overlaps(rules).map((o) => [o.higher, o.lower])).toEqual([
      [0, 1],
      [0, 2],
    ]);
    expect(hiddenRules(rules)).toEqual([1]);
    const warnings = overlapWarnings(rules);
    expect(warnings.get(1)?.[0]).toBe("Never shows: rules above it cover all of its time.");
    expect(warnings.get(2)).toEqual(["Overlaps “Night” (Mon 06:30–07:00); “Night” wins there."]);
    expect(warnings.has(0)).toBe(false);
  });

  it("names the actual winning rule where several rules overlap", () => {
    const rules = [rule("First", "07:00", "09:00", ["mon"]), rule("Second", "08:00", "10:00", ["mon"]), rule("Third", "08:30", "10:30", ["mon"])];
    expect(overlapWarnings(rules).get(2)).toEqual([
      "Overlaps “First” (Mon 08:30–09:00); “First” wins there.",
      "Overlaps “Second” (Mon 09:00–10:00); “Second” wins there.",
    ]);
  });

  it("describes day sets and minutes", () => {
    expect(describeDays(["mon", "tue", "wed", "thu", "fri"])).toBe("Mon–Fri");
    expect(describeDays(["sat", "sun"])).toBe("Weekends");
    expect(describeDays(["mon", "wed"])).toBe("Mon, Wed");
    expect(describeDays(["sun", "sat", "fri", "thu", "wed", "tue", "mon"])).toBe("Every day");
    expect(formatMinutes(1439)).toBe("23:59");
    expect(formatMinutes(-30)).toBe("23:30");
  });

  it("reads the week minute in a time zone", () => {
    const instant = new Date("2026-11-29T23:30:00Z"); // Sunday in London, Monday in Sydney
    expect(zonedWeekMinute(instant, "Europe/London")).toEqual({ day: 6, minute: 1410 });
    expect(zonedWeekMinute(instant, "Australia/Sydney")).toEqual({ day: 0, minute: 630 });
    expect(zonedTime("2026-06-21T03:43:00Z", "Europe/London")).toBe("04:43");
  });
});

describe("form reducer", () => {
  it("starts a weekday morning train rule in the draft only", () => {
    const draft = reduce(SETTINGS, { type: "rule.add", rule: trainRule() });
    expect(draft.rules[0]).toMatchObject({ name: "Morning trains", days: ["mon", "tue", "wed", "thu", "fri"], start: "09:00", end: "10:00", target: { kind: "app", app: "uk_rail" } });
    expect(SETTINGS.rules).toEqual([]);
  });
  it("makes unique, stable ids", () => {
    expect(uniqueId("Morning Rush!", [])).toBe("morning-rush");
    expect(uniqueId("Morning", ["morning", "morning-2"])).toBe("morning-3");
    expect(uniqueId("☀︎", [])).toBe("item");
  });

  it("adds, moves and removes rules", () => {
    let s = reduce(SETTINGS, { type: "rule.add", rule: newRule(SETTINGS, "clock") });
    s = reduce(s, { type: "rule.add", rule: { ...newRule(s, "clock"), name: "Rule 1" } });
    expect(s.rules.map((r) => r.id)).toEqual(["rule-1", "rule-1-2"]);
    expect(s.rules[0]?.target).toEqual({ kind: "playlist", playlist: "default" });
    s = reduce(s, { type: "rule.move", index: 1, delta: -1 });
    expect(s.rules.map((r) => r.id)).toEqual(["rule-1-2", "rule-1"]);
    expect(reduce(s, { type: "rule.move", index: 0, delta: -1 })).toBe(s);
    s = reduce(s, { type: "rule.update", index: 0, patch: { start: "06:30" } });
    expect(s.rules[0]?.start).toBe("06:30");
    s = reduce(s, { type: "rule.remove", index: 0 });
    expect(s.rules.map((r) => r.id)).toEqual(["rule-1"]);
  });

  it("keeps playlists that are in use", () => {
    let s = reduce(SETTINGS, { type: "playlist.add", name: "Morning" });
    s = reduce(s, { type: "rule.add", rule: { ...newRule(s, "clock"), name: "Commute", target: { kind: "playlist", playlist: "morning" } } });
    expect(playlistUsers(s, "default")).toEqual(["Default"]);
    expect(playlistUsers(s, "morning")).toEqual(["Commute"]);
    expect(reduce(s, { type: "playlist.remove", index: 1 })).toBe(s);
    s = reduce(s, { type: "rule.remove", index: 0 });
    expect(reduce(s, { type: "playlist.remove", index: 1 }).playlists.map((p) => p.id)).toEqual(["default"]);
  });

  it("keeps at least one brightness point", () => {
    expect(reduce(SETTINGS, { type: "point.remove", index: 0 })).toBe(SETTINGS);
    const two = reduce(SETTINGS, { type: "point.add" });
    expect(two.brightness.points).toHaveLength(2);
    expect(reduce(two, { type: "point.remove", index: 0 }).brightness.points[0]?.time).toBe("12:00");
  });

  it("maps server errors onto sections", () => {
    const errors = { "rules.2.start": "bad", "rules.2": "whole", "rules.0.target.playlist": "missing", night: "x" };
    expect(errorsUnder(errors, "rules.2.")).toEqual({ start: "bad", "": "whole" });
    expect([...errorIndices(errors, "rules")]).toEqual([2, 0]);
  });
});

describe("brightness profile", () => {
  const point = (p: Partial<BrightnessPoint>): BrightnessPoint => ({ at: "time", time: "07:00", offset_min: 0, brightness: 50, ...p });

  it("carries the last level over midnight", () => {
    const levels = brightnessProfile([point({ time: "07:00", brightness: 80 }), point({ time: "22:00", brightness: 10 })], null, 100);
    expect(levels).toEqual([
      { start: 0, end: 420, brightness: 10 },
      { start: 420, end: 1320, brightness: 80 },
      { start: 1320, end: 1440, brightness: 10 },
    ]);
  });

  it("places sun points with offsets, or at midnight in polar conditions", () => {
    const sun = { sunrise: 480, sunset: 960, polar: null };
    expect(pointMinute(point({ at: "sunset", offset_min: 30 }), sun)).toBe(990);
    expect(pointMinute(point({ at: "sunrise" }), null)).toBeNull();
    const polarNight = { sunrise: null, sunset: null, polar: "night" as const };
    expect(pointMinute(point({ at: "sunset" }), polarNight)).toBe(0);
    expect(pointMinute(point({ at: "sunrise" }), polarNight)).toBeNull();
    expect(brightnessProfile([point({ at: "sunrise" })], null, 64)).toEqual([{ start: 0, end: 1440, brightness: 64 }]);
  });
});

describe("why", () => {
  const base: SchedulerStatus = {
    active: "clock",
    mode: "schedule",
    reason: { label: "Schedule: Morning", until: null, returns_to: null },
    since: "2026-11-28T09:00:00Z",
    next_change_at: "2026-11-28T09:00:12Z",
    next_app: "weather",
    override: null,
    interruption: null,
    queued: [],
    playlist: "morning",
    playlist_index: 0,
    rule: "morning",
    pin: null,
    night: false,
    brightness: 80,
  };
  const now = new Date("2026-11-28T09:00:00Z").getTime();
  const name = (id: string) => `${id.charAt(0).toUpperCase()}${id.slice(1)}`;

  it("explains rotation, events and pins", () => {
    expect(describeWhy(base, name, now)).toEqual({ reason: "Schedule: Morning", next: "next: Weather in 12 s", tone: "auto" });
    const event = { ...base, mode: "event" as const, next_app: "clock", reason: { label: "Event: Aircraft overhead", until: null, returns_to: "clock" } };
    expect(describeWhy(event, name, now).next).toBe("returns to Clock in 12 s");
    expect(describeWhy({ ...base, mode: "pin", next_change_at: null }, name, now).next).toBe("until you resume the schedule");
    expect(describeWhy({ ...base, mode: "default", next_app: null, next_change_at: null }, name, now).next).toBeNull();
  });

  it("says what is announced and that it can be stopped", () => {
    const pending = {
      source: "aircraft",
      kind: "overhead",
      title: "BAW123 overhead",
      detail: null,
      priority: 75,
      priority_name: "high" as const,
      trigger: "planes",
      trigger_name: "Planes",
      app: "aircraft",
      arrived: "2026-11-28T09:00:00Z",
      until: "2026-11-28T09:00:33Z",
      starts_at: "2026-11-28T09:00:03Z",
    };
    const announced = { ...base, pending, next_app: "aircraft", next_change_at: "2026-11-28T09:00:03Z" };
    expect(describeWhy(announced, name, now)).toEqual({
      reason: "Schedule: Morning",
      next: "BAW123 overhead: Aircraft in 3 s · stay or go now",
      tone: "auto",
    });
  });
});
