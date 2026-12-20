import { createElement as h } from "react";
import { renderToStaticMarkup as render } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { WeekPreview } from "../../api/schedule";
import type { AutomationSettings, Weekday } from "../../api/types";
import { RulePresets } from "./RulePresets";
import { WeekTimeline } from "./WeekTimeline";

const target = { kind: "app", app: "rail" } as const;
const fallback = { kind: "playlist", playlist: "day" } as const;
const settings: AutomationSettings = {
  default: fallback, playlists: [{ id: "day", name: "Daytime", items: [], default_dwell_s: 30 }],
  rules: ["Commute", "News"].map((name, i) => ({
    name, id: String(i), enabled: true, days: ["mon"], start: "09:00", end: "10:00",
    target: i ? fallback : target,
  })),
  night: { enabled: true, start: "00:00", end: "09:00", brightness: 15, app: "clock" },
  triggers: [], takeovers: { min_gap_s: 0 }, brightness: { enabled: false, points: [] },
};
const plan: WeekPreview = {
  today: "2026-10-19", idle: false, fallback, unavailable: [],
  days: Array.from({ length: 7 }, (_, i) => {
    const minutes = i === 6 ? 1500 : 1440;
    return {
      date: "2026-10-" + String(19 + i), minutes, now: i === 0 ? 570 : null,
      blocks: i === 0 ? [
        { offset: 0, duration: 540, start: "00:00", end: "09:00", target: { kind: "app", app: "clock" }, rule: null, overrides: [], source: "night" },
        { offset: 540, duration: 60, start: "09:00", end: "10:00", target, rule: 0, overrides: [1], source: "rule" },
        { offset: 600, duration: 840, start: "10:00", end: "24:00", target: fallback, rule: null, overrides: [], source: "default" },
      ] : [{ offset: 0, duration: minutes, start: "00:00", end: "24:00", source: "default", rule: null, overrides: [], target: fallback }],
    };
  }),
};
const name = (app: string) => app === "rail" ? "Trains" : "Clock";
function timeline(preview: WeekPreview | null, day: Weekday | null = null, error?: string) {
  return render(h(WeekTimeline, { plan: preview, settings, name, day, week: 0, error,
    timeZone: "Europe/London", onDay: vi.fn(), onWeek: vi.fn(), onSelect: vi.fn() }));
}

describe("weekly schedule", () => {
  it("explains overlapping rules and links only winning rules in the key", () => {
    const html = timeline(plan);
    expect(html).toContain("09:00–10:00 · Trains · Commute");
    expect(html).toContain("Ahead of News");
    expect(html).toContain('aria-label="Edit Commute"');
    expect(html).not.toContain('aria-label="Edit News"');
    expect(html).toContain("Night mode");
    expect(html).toContain("▸ Daytime");
    expect(html).toContain('aria-current="date"');
  });
  it("labels the 25-hour day and preserves the current date while inspecting another day", () => {
    const html = timeline(plan, "sun");
    expect(html).toContain("25 h day");
    expect(html).toContain("Clock change");
    expect(html).toContain('aria-label="Sunday schedule"');
    expect(html).toContain('aria-label="Monday" aria-pressed="false" aria-current="date"');
    expect(html).not.toContain("Ahead of News");
  });
  it("distinguishes a missing default from a loading or failed preview", () => {
    const html = timeline({ ...plan, idle: true, days: plan.days.map(row => ({
      ...row, now: null, blocks: [{ start: "00:00", end: "24:00", offset: 0, duration: row.minutes, source: "idle", rule: null, target, overrides: [] }],
    })) });
    expect(html).toContain("Default unavailable");
    expect(html).not.toContain('aria-current="date"');
    expect(timeline(null)).toContain('aria-busy="true"');
    expect(timeline(null, null, "Invalid start")).toContain('role="alert"');
    expect(timeline(null, null, "Invalid start")).toContain('aria-busy="false"');
  });
  it("allows secondary screens to copy presets and reserves removal for the main screen", () => {
    const props = { name, settings, add: vi.fn(), remove: null };
    expect(render(h(RulePresets, props))).toBe("");
    const shared = { ...props, settings: { ...settings, presets: settings.rules } };
    const secondary = render(h(RulePresets, shared));
    expect(secondary).toContain("Use preset");
    expect(secondary).toContain("09:00–10:00 · Trains");
    expect(secondary).not.toContain("Remove preset");
    expect(render(h(RulePresets, { ...shared, remove: vi.fn() }))).toContain("Remove preset");
  });
});
