/** A creation carries visual choices or time slots. Nothing is a local database identifier. */
import type { AutomationSettings, JsonObject, PanelTheme, PlaylistItem, ScheduleRule, Target } from "../api/types";
import { MAX_PLAYLISTS, MAX_RULES, uniqueId } from "../lib/automation/form";
import { DAYS, WEEKDAYS } from "../lib/automation/timeline";
import { scenes, type CityScene } from "../lib/city";

export const themes: Record<PanelTheme, [string, string]> = {
  instrument: ["Instrument", "#dcdcdc"], amber: ["Amber terminal", "#ffb538"],
  blueprint: ["Blueprint", "#78d6ff"], midnight: ["Midnight", "#c7adff"], mint: ["Green phosphor", "#6effbd"],
};
const envelope = { format: "pixelhub-creation", version: 1 } as const;
const lighting = ["local", "day", "twilight", "night"] as const;
const layers = ["none", "skyline", "fireflies", "airship"] as const;
const atmosphere = ["automatic", "clear", "snow", "rain", "thunderstorm"] as const;

type SceneStyle = {
  scene: CityScene; lighting: typeof lighting[number]; layer: typeof layers[number];
  atmosphere: typeof atmosphere[number]; clock: boolean;
};
export type Slot = Omit<ScheduleRule, "id" | "name" | "target"> & { items: readonly PlaylistItem[] };
export type Creation = typeof envelope & (
  | { kind: "scene"; style: SceneStyle }
  | { kind: "theme"; theme: PanelTheme }
  | { kind: "schedule"; slots: readonly Slot[] }
);
export const samples: readonly Creation[] = [
  { ...envelope, kind: "scene", style: { scene: "kingdom", lighting: "twilight", layer: "fireflies", atmosphere: "clear", clock: false } },
  { ...envelope, kind: "scene", style: { scene: "railway", lighting: "day", layer: "none", atmosphere: "snow", clock: true } },
  { ...envelope, kind: "theme", theme: "mint" },
  { ...envelope, kind: "schedule", slots: [
    { days: WEEKDAYS, enabled: true, start: "07:00", end: "09:00", items: [{ app: "clock", duration_s: 30 }, { app: "weather", duration_s: 15 }] },
    { days: DAYS, enabled: true, start: "20:00", end: "22:00", items: [{ app: "living_city", duration_s: null }] },
  ] },
];

function check(valid: boolean, reason = "This file contains invalid or unsupported settings."): asserts valid {
  if (!valid) throw new Error(reason);
}
function record(value: unknown, keys: string): Record<string, unknown> {
  check(typeof value === "object" && value !== null && !Array.isArray(value));
  const allowed = keys.split(" ");
  check(Object.keys(value).every(key => allowed.includes(key)));
  return value as Record<string, unknown>;
}
function choice<T extends string>(value: unknown, options: readonly T[]): T {
  check(typeof value === "string" && options.some(item => value === item));
  return value as T;
}
function date(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  check(typeof value === "string" && /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(value) && value >= "0001-01-01"
    && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().startsWith(value));
  return value;
}
function slot(value: unknown): Slot {
  const { days, enabled, start, end, start_date, end_date, sun, items } = record(value, "days enabled start end start_date end_date sun items");
  check(Array.isArray(days) && days.length > 0 && days.length <= 7 && days.length === new Set(days).size);
  const time = /^(?:[01]\d|2[0-3]):[0-5]\d$/;
  check(typeof enabled === "boolean" && typeof start === "string" && typeof end === "string" && time.test(start) && time.test(end));
  const first = date(start_date), last = date(end_date);
  check(!first || (first <= "9998-12-31" && (!last || last >= first)));
  check(Array.isArray(items) && items.length > 0 && items.length <= 50);
  return {
    days: days.map(day => choice(day, DAYS)), enabled, start, end, start_date: first, end_date: last,
    sun: sun == null ? null : choice(sun, ["day", "night"] as const),
    items: items.map(item => {
      const { app, duration_s } = record(item, "app duration_s");
      check(typeof app === "string" && app.length <= 40 && /^[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*$/.test(app));
      check((duration_s === null && items.length === 1) ||
        (typeof duration_s === "number" && Number.isInteger(duration_s) && duration_s >= 5 && duration_s <= 86400));
      return { app, duration_s };
    }),
  };
}

/** Reject extra keys before any file data is used in previews, URLs or API calls. */
export function readCreation(value: unknown): Creation {
  const item = record(value, "format version kind style theme slots");
  check(item.format === envelope.format && item.version === 1 && Object.keys(item).length === 4,
    "Choose a PixelHub creation, version 1.");
  if (item.kind === "theme") {
    return { ...envelope, kind: "theme", theme: choice(item.theme, Object.keys(themes) as PanelTheme[]) };
  }
  if (item.kind === "scene") {
    const style = record(item.style, "scene lighting layer atmosphere clock");
    check(typeof style.clock === "boolean");
    return { ...envelope, kind: "scene", style: {
      scene: choice(style.scene, Object.keys(scenes) as CityScene[]), clock: style.clock,
      lighting: choice(style.lighting, lighting), layer: choice(style.layer, layers), atmosphere: choice(style.atmosphere, atmosphere),
    } };
  }
  check(item.kind === "schedule" && Array.isArray(item.slots) && item.slots.length > 0 && item.slots.length <= MAX_RULES);
  return { ...envelope, kind: "schedule", slots: item.slots.map(slot) };
}

export function sceneCreation(config: JsonObject): Creation {
  const { scene, lighting, layer, atmosphere, clock } = config;
  return readCreation({ ...envelope, kind: "scene", style: { scene, lighting, layer, atmosphere, clock } });
}

export function themeCreation(theme: PanelTheme): Creation {
  return readCreation({ ...envelope, kind: "theme", theme });
}

export function scheduleCreation(settings: AutomationSettings, rules: readonly ScheduleRule[]): Creation {
  check(rules.length > 0, "This schedule has no weekly rules to share.");
  return readCreation({ ...envelope, kind: "schedule", slots: rules.map(rule => {
    const { start, end, days, start_date, end_date, enabled, sun, target } = rule;
    const list = target.kind === "playlist" ? settings.playlists.find(item => item.id === target.playlist) : undefined;
    const items = target.kind === "app" ? [{ app: target.app, duration_s: null }] :
      list?.items.map(item => ({ app: item.app, duration_s: item.duration_s ?? list.default_dwell_s }));
    check(!!items?.length, "A rule points to a missing or empty playlist.");
    return { start, end, days, start_date, end_date, enabled, sun, items };
  }) });
}

export function addPresets(settings: AutomationSettings, slots: readonly Slot[], installed: ReadonlySet<string>): AutomationSettings {
  const presets = [...(settings.presets ?? [])];
  const playlists = [...settings.playlists];
  check(presets.length + slots.length <= MAX_RULES, "Remove unused shared presets to make room.");
  const imported = new Map<string, string>();
  for (const { items, ...rule } of slots) {
    for (const { app } of items) check(installed.has(app), `This hub does not have the built-in app “${app}”.`);
    const first = items[0];
    check(!!first);
    let target: Target;
    if (first.duration_s === null) {
      target = { kind: "app", app: first.app };
    } else {
      const key = JSON.stringify(items);
      let playlist = imported.get(key);
      if (!playlist) {
        check(playlists.length < MAX_PLAYLISTS, "Remove unused playlists to make room.");
        playlist = uniqueId("shared-rotation", playlists.map(p => p.id));
        imported.set(key, playlist);
        playlists.push({ id: playlist, name: `Shared rotation ${playlists.length + 1}`, default_dwell_s: first.duration_s, items });
      }
      target = { kind: "playlist", playlist };
    }
    const name = `Shared ${rule.start} · ${presets.length + 1}`;
    presets.push({ ...rule, id: uniqueId(name, presets.map(p => p.id)), name, target });
  }
  return { ...settings, presets, playlists };
}
