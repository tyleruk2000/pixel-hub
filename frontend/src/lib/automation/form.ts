/** The Automation page's draft: one settings document edited through a pure reducer. */

import type {
  AutomationSettings,
  BrightnessPoint,
  BrightnessSchedule,
  EventTrigger,
  NightMode,
  Playlist,
  ScheduleRule,
  TakeoverSettings,
  Target,
} from "../../api/types";
import { WEEKDAYS } from "./timeline";

export const MAX_PLAYLISTS = 20;
export const MAX_RULES = 50;
export const MAX_TRIGGERS = 30;
export const MAX_POINTS = 12;
export const RAIL_APP = "uk_rail";

export const PRIORITY_LEVELS = [
  { name: "low", value: 10 },
  { name: "normal", value: 50 },
  { name: "high", value: 75 },
  { name: "critical", value: 100 },
] as const;

export type Action =
  | { readonly type: "reset"; readonly settings: AutomationSettings }
  | { readonly type: "playlist.add"; readonly name: string }
  | { readonly type: "playlist.update"; readonly index: number; readonly patch: Partial<Omit<Playlist, "id">> }
  | { readonly type: "playlist.remove"; readonly index: number }
  | { readonly type: "default"; readonly target: Target }
  | { readonly type: "preset.add"; readonly rule: ScheduleRule }
  | { readonly type: "preset.remove"; readonly index: number }
  | { readonly type: "rule.add"; readonly rule: Omit<ScheduleRule, "id"> }
  | { readonly type: "rule.update"; readonly index: number; readonly patch: Partial<Omit<ScheduleRule, "id">> }
  | { readonly type: "rule.move"; readonly index: number; readonly delta: -1 | 1 }
  | { readonly type: "rule.remove"; readonly index: number }
  | { readonly type: "trigger.add"; readonly trigger: Omit<EventTrigger, "id"> }
  | { readonly type: "trigger.update"; readonly index: number; readonly patch: Partial<Omit<EventTrigger, "id">> }
  | { readonly type: "trigger.move"; readonly index: number; readonly delta: -1 | 1 }
  | { readonly type: "trigger.remove"; readonly index: number }
  | { readonly type: "takeovers"; readonly patch: Partial<TakeoverSettings> }
  | { readonly type: "night"; readonly patch: Partial<NightMode> }
  | { readonly type: "brightness"; readonly patch: Partial<Omit<BrightnessSchedule, "points">> }
  | { readonly type: "point.add" }
  | { readonly type: "point.update"; readonly index: number; readonly patch: Partial<BrightnessPoint> }
  | { readonly type: "point.remove"; readonly index: number };

/** A stable id from a name, unique among `taken` ("Morning" → "morning", "morning-2"). */
export function uniqueId(name: string, taken: Iterable<string>): string {
  const used = new Set(taken);
  const base =
    name
      .toLowerCase()
      .normalize("NFKD")
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 32) || "item";
  if (!used.has(base)) return base;
  for (let n = 2; ; n++) if (!used.has(`${base}-${n}`)) return `${base}-${n}`;
}

function move<T>(items: readonly T[], index: number, delta: -1 | 1): readonly T[] {
  const target = index + delta;
  if (index < 0 || target < 0 || index >= items.length || target >= items.length) return items;
  const next = [...items];
  const [item] = next.splice(index, 1);
  if (item === undefined) return items;
  next.splice(target, 0, item);
  return next;
}

function patchAt<T>(items: readonly T[], index: number, patch: Partial<T>): readonly T[] {
  return items.map((item, i) => (i === index ? { ...item, ...patch } : item));
}

/** What refers to a playlist (rule names, and "Default"); it cannot be deleted while used. */
export function playlistUsers(settings: AutomationSettings, id: string): string[] {
  const users = settings.rules.filter((r) => r.target.kind === "playlist" && r.target.playlist === id).map((r) => r.name);
  for (const preset of settings.presets ?? []) {
    if (preset.target.kind === "playlist" && preset.target.playlist === id) users.push(`Preset · ${preset.name}`);
  }
  if (settings.default.kind === "playlist" && settings.default.playlist === id) users.unshift("Default");
  return users;
}

export function reduce(settings: AutomationSettings, action: Action): AutomationSettings {
  switch (action.type) {
    case "reset":
      return action.settings;
    case "playlist.add": {
      if (settings.playlists.length >= MAX_PLAYLISTS) return settings;
      const id = uniqueId(action.name, settings.playlists.map((p) => p.id));
      return { ...settings, playlists: [...settings.playlists, { id, name: action.name, default_dwell_s: 30, items: [] }] };
    }
    case "playlist.update":
      return { ...settings, playlists: patchAt<Playlist>(settings.playlists, action.index, action.patch) };
    case "playlist.remove": {
      const playlist = settings.playlists[action.index];
      if (!playlist || playlistUsers(settings, playlist.id).length) return settings;
      return { ...settings, playlists: settings.playlists.filter((_, i) => i !== action.index) };
    }
    case "default":
      return { ...settings, default: action.target };
    case "preset.add": {
      const presets = settings.presets ?? [];
      if (presets.length >= MAX_RULES) return settings;
      const id = uniqueId(action.rule.name, presets.map((rule) => rule.id));
      return { ...settings, presets: [...presets, { ...action.rule, id }] };
    }
    case "preset.remove":
      return { ...settings, presets: settings.presets?.filter((_, i) => i !== action.index) ?? [] };
    case "rule.add": {
      if (settings.rules.length >= MAX_RULES) return settings;
      const id = uniqueId(action.rule.name, settings.rules.map((r) => r.id));
      return { ...settings, rules: [...settings.rules, { ...action.rule, id }] };
    }
    case "rule.update":
      return { ...settings, rules: patchAt<ScheduleRule>(settings.rules, action.index, action.patch) };
    case "rule.move": {
      const rules = move(settings.rules, action.index, action.delta);
      return rules === settings.rules ? settings : { ...settings, rules };
    }
    case "rule.remove":
      return { ...settings, rules: settings.rules.filter((_, i) => i !== action.index) };
    case "trigger.add": {
      if (settings.triggers.length >= MAX_TRIGGERS) return settings;
      const id = uniqueId(action.trigger.name, settings.triggers.map((t) => t.id));
      return { ...settings, triggers: [...settings.triggers, { ...action.trigger, id }] };
    }
    case "trigger.update":
      return { ...settings, triggers: patchAt<EventTrigger>(settings.triggers, action.index, action.patch) };
    case "trigger.move": {
      const triggers = move(settings.triggers, action.index, action.delta);
      return triggers === settings.triggers ? settings : { ...settings, triggers };
    }
    case "trigger.remove":
      return { ...settings, triggers: settings.triggers.filter((_, i) => i !== action.index) };
    case "takeovers":
      return { ...settings, takeovers: { ...settings.takeovers, ...action.patch } };
    case "night":
      return { ...settings, night: { ...settings.night, ...action.patch } };
    case "brightness":
      return { ...settings, brightness: { ...settings.brightness, ...action.patch } };
    case "point.add": {
      const points = settings.brightness.points;
      if (points.length >= MAX_POINTS) return settings;
      const point: BrightnessPoint = { at: "time", time: "12:00", offset_min: 0, brightness: 60 };
      return { ...settings, brightness: { ...settings.brightness, points: [...points, point] } };
    }
    case "point.update":
      return { ...settings, brightness: { ...settings.brightness, points: patchAt(settings.brightness.points, action.index, action.patch) } };
    case "point.remove": {
      const points = settings.brightness.points;
      if (points.length <= 1) return settings;
      return { ...settings, brightness: { ...settings.brightness, points: points.filter((_, i) => i !== action.index) } };
    }
  }
}

export function newRule(settings: AutomationSettings, fallbackApp: string): Omit<ScheduleRule, "id"> {
  const playlist = settings.playlists[0];
  const target: Target = playlist ? { kind: "playlist", playlist: playlist.id } : { kind: "app", app: fallbackApp };
  return { name: `Rule ${settings.rules.length + 1}`, enabled: true, days: WEEKDAYS, start: "07:00", end: "09:00", target };
}

export function trainRule(): Omit<ScheduleRule, "id"> {
  return { name: "Morning trains", enabled: true, days: WEEKDAYS, start: "09:00", end: "10:00", target: { kind: "app", app: RAIL_APP } };
}

export function newTrigger(settings: AutomationSettings): Omit<EventTrigger, "id"> {
  return {
    name: `Trigger ${settings.triggers.length + 1}`,
    enabled: true,
    source: null,
    kind: null,
    min_priority: 50,
    action: { kind: "app", app: null },
    hold_s: 30,
    max_hold_s: 300,
    cooldown_s: 60,
    debounce_s: 30,
    suppress_at_night: true,
    days: ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    active_from: null,
    active_until: null,
    announce_s: 0,
    until_clear: false,
    ends_kind: null,
  };
}

/** Server field errors under `prefix` ("rules.2."), keyed by the rest of the path. */
export function errorsUnder(errors: Readonly<Record<string, string>>, prefix: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [path, message] of Object.entries(errors)) {
    if (path === prefix.replace(/\.$/, "")) out[""] = message;
    else if (path.startsWith(prefix)) out[path.slice(prefix.length)] = message;
  }
  return out;
}

export function priorityName(value: number): (typeof PRIORITY_LEVELS)[number]["name"] {
  if (value >= 90) return "critical";
  if (value >= 75) return "high";
  if (value >= 50) return "normal";
  return "low";
}

/** Server errors for an index-addressed section, by index ("rules.3.start" → 3). */
export function errorIndices(errors: Readonly<Record<string, string>>, section: string): Set<number> {
  const out = new Set<number>();
  for (const path of Object.keys(errors)) {
    const match = new RegExp(`^${section}\\.(\\d+)`).exec(path);
    if (match?.[1] !== undefined) out.add(Number(match[1]));
  }
  return out;
}

/** "▸ Morning" for a playlist, the app's name for an app. */
export function targetLabel(target: Target, settings: AutomationSettings, name: (app: string) => string): string {
  if (target.kind === "app") return name(target.app);
  return `▸ ${settings.playlists.find((p) => p.id === target.playlist)?.name ?? target.playlist}`;
}
