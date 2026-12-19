/**
 * Week-timeline maths for schedule rules: which rule wins where, and where rules
 * overlap. Minutes are wall-clock minutes of a local day (0–1440); days are
 * Monday-first indices (0 = Mon). DST is ignored here: this is for drawing.
 */

import type { AppInfo, AutomationSettings, ScheduleRule, SunToday, Target, Weekday } from "../../api/types";

import type { SunMinutes } from "./brightness";

export const DAYS: readonly Weekday[] = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
export const DAY_SHORT: Readonly<Record<Weekday, string>> = { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun" };
export const DAY_NAME: Readonly<Record<Weekday, string>> = { mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday" };
export const WEEKDAYS = DAYS.slice(0, 5);
export const WEEKEND = DAYS.slice(5);
export const DAY_MINUTES = 1440;

/** Distinct, panel-friendly hues for rules, in list order. */
export const RULE_COLOURS = ["#ffb000", "#5fd38a", "#6cb6ff", "#b88cff", "#ff8a5b", "#e8d66b", "#5fd3c6", "#ff7aa8"] as const;

export function ruleColour(index: number): string {
  return RULE_COLOURS[index % RULE_COLOURS.length] ?? "#ffb000";
}

export interface Span {
  readonly day: number;
  readonly start: number;
  readonly end: number;
}

/** A stretch of one day row where `rule` (an index into the rule list) is in effect. */
export interface Block extends Span {
  readonly rule: number;
}

export interface DayBlock extends Span {
  /** Rule index, or null when the default (or idle app) fills the time. */
  readonly rule: number | null;
}

export interface WeekPlan {
  readonly rules: readonly ScheduleRule[];
  readonly days: readonly (readonly DayBlock[])[];
  readonly fallback: { readonly source: "default" | "idle"; readonly target: Target };
}

export function toMinutes(time: string): number {
  const [h, m] = time.split(":").map(Number);
  return (h ?? 0) * 60 + (m ?? 0);
}

export function formatMinutes(minutes: number): string {
  const m = ((Math.round(minutes) % DAY_MINUTES) + DAY_MINUTES) % DAY_MINUTES;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

export function formatSpan({ start, end }: Span): string {
  return `${formatMinutes(start)}–${end === DAY_MINUTES ? "24:00" : formatMinutes(end)}`;
}

/** The rule's periods cut at midnight: an overnight period continues on the next row
 * (Sunday night continues on Monday). Equal start and end is a whole day. */
export function ruleSpans(rule: Pick<ScheduleRule, "days" | "start" | "end">): Span[] {
  const start = toMinutes(rule.start);
  const end = toMinutes(rule.end);
  const spans: Span[] = [];
  for (const weekday of rule.days) {
    const day = DAYS.indexOf(weekday);
    if (day < 0) continue;
    if (end > start) {
      spans.push({ day, start, end });
      continue;
    }
    spans.push({ day, start, end: DAY_MINUTES });
    if (end > 0) spans.push({ day: (day + 1) % 7, start: 0, end });
  }
  return spans;
}

export function sunMinutes(sun: SunToday | null, timeZone: string): SunMinutes | null {
  if (!sun) return null;
  const minute = (iso: string | null) => (iso ? toMinutes(zonedTime(iso, timeZone)) : null);
  return { sunrise: minute(sun.sunrise), sunset: minute(sun.sunset), polar: sun.polar };
}

/** The preview estimates each day with today's sun times. The server calculates each date. */
function activeSpans(rule: ScheduleRule, sun: SunMinutes | null): Span[] {
  if (!rule.enabled) return [];
  const spans = ruleSpans(rule);
  if (!rule.sun) return spans;
  if (!sun) return [];
  if (sun.polar) return sun.polar === rule.sun ? spans : [];
  const { sunrise, sunset } = sun;
  if (sunrise === null || sunset === null) return [];
  // In some time zones daylight wraps past midnight.
  const start = rule.sun === "day" ? sunrise : sunset;
  const end = rule.sun === "day" ? sunset : sunrise;
  const light = ruleSpans({ days: DAYS, start: formatMinutes(start), end: formatMinutes(end) });
  return intersect(spans, light);
}

/** For each day row, which enabled rule is in effect when (first in the list wins). */
export function effectiveBlocks(rules: readonly ScheduleRule[], sun: SunMinutes | null = null): Block[] {
  const spans = rules.map((rule) => activeSpans(rule, sun));
  const blocks: Block[] = [];
  for (let day = 0; day < 7; day++) {
    const edges = new Set<number>([0, DAY_MINUTES]);
    spans.forEach((list) => {
      for (const s of list) if (s.day === day) edges.add(s.start).add(s.end);
    });
    const sorted = [...edges].sort((a, b) => a - b);
    for (let i = 0; i + 1 < sorted.length; i++) {
      const start = sorted[i] ?? 0;
      const end = sorted[i + 1] ?? 0;
      const rule = spans.findIndex((list) => list.some((s) => s.day === day && s.start <= start && s.end >= end));
      if (rule < 0) continue;
      const last = blocks.at(-1);
      if (last && last.day === day && last.rule === rule && last.end === start) blocks[blocks.length - 1] = { ...last, end };
      else blocks.push({ day, start, end, rule });
    }
  }
  return blocks;
}

/** A typical week of scheduled content, before pins, night mode or interruptions. */
export function planWeek(settings: AutomationSettings, apps: readonly Pick<AppInfo, "id" | "enabled" | "renderable">[], sun: SunMinutes | null = null): WeekPlan {
  const appsAvailable = new Set(apps.filter((app) => app.enabled && app.renderable).map((app) => app.id));
  const playlistsAvailable = new Set(settings.playlists.filter((playlist) => playlist.items.some((item) => appsAvailable.has(item.app))).map((playlist) => playlist.id));
  const usable = (target: Target) => target.kind === "app" ? appsAvailable.has(target.app) : playlistsAvailable.has(target.playlist);
  const rules = settings.rules.map((rule) => rule.enabled && !usable(rule.target) ? { ...rule, enabled: false } : rule);
  const blocks = effectiveBlocks(rules, sun);
  const fallback: WeekPlan["fallback"] = usable(settings.default)
    ? { source: "default", target: settings.default }
    : { source: "idle", target: { kind: "app", app: appsAvailable.values().next().value ?? "clock" } };

  const days = DAYS.map((_, day) => {
    const dayBlocks: DayBlock[] = [];
    let start = 0;
    for (const block of blocks.filter((b) => b.day === day)) {
      if (block.start > start) dayBlocks.push({ day, start, end: block.start, rule: null });
      dayBlocks.push(block);
      start = block.end;
    }
    if (start < DAY_MINUTES) dayBlocks.push({ day, start, end: DAY_MINUTES, rule: null });
    return dayBlocks;
  });
  return { rules, days, fallback };
}

function intersect(a: readonly Span[], b: readonly Span[]): Span[] {
  const out: Span[] = [];
  for (const x of a)
    for (const y of b) {
      if (x.day !== y.day) continue;
      const start = Math.max(x.start, y.start);
      const end = Math.min(x.end, y.end);
      if (end > start) out.push({ day: x.day, start, end });
    }
  return out.sort((p, q) => p.day - q.day || p.start - q.start);
}

export interface Overlap {
  /** Index of the rule that wins (earlier in the list). */
  readonly higher: number;
  readonly lower: number;
  readonly spans: readonly Span[];
}

/** Pairs of enabled rules whose periods overlap; the earlier rule wins there. */
export function overlaps(rules: readonly ScheduleRule[]): Overlap[] {
  const spans = rules.map((rule) => (rule.enabled ? ruleSpans(rule) : []));
  const out: Overlap[] = [];
  spans.forEach((a, higher) => {
    spans.forEach((b, lower) => {
      if (lower <= higher) return;
      const shared = intersect(a, b);
      if (shared.length) out.push({ higher, lower, spans: shared });
    });
  });
  return out;
}

/** Enabled rules that never take effect because earlier rules cover all of their time. */
export function hiddenRules(rules: readonly ScheduleRule[], blocks = effectiveBlocks(rules)): number[] {
  const shown = new Set(blocks.map((b) => b.rule));
  return rules.flatMap((rule, index) => (rule.enabled && !shown.has(index) ? [index] : []));
}

/** "Mon–Fri", "Every day", "Weekends", "Mon, Wed". */
export function describeDays(days: readonly Weekday[]): string {
  const set = new Set(days);
  const indices = DAYS.map((d, i) => (set.has(d) ? i : -1)).filter((i) => i >= 0);
  if (indices.length === 7) return "Every day";
  if (indices.length === 2 && set.has("sat") && set.has("sun")) return "Weekends";
  const contiguous = indices.length > 2 && indices.every((d, i) => i === 0 || d === (indices[i - 1] ?? -2) + 1);
  if (contiguous) return `${DAY_SHORT[DAYS[indices[0] ?? 0] ?? "mon"]}–${DAY_SHORT[DAYS[indices.at(-1) ?? 0] ?? "mon"]}`;
  return indices.map((i) => DAY_SHORT[DAYS[i] ?? "mon"]).join(", ");
}

/** One sentence per overlap, e.g. "Evening is hidden by Night on Mon–Fri 23:00–23:30". */
export function overlapWarnings(rules: readonly ScheduleRule[], sun: SunMinutes | null = null): Map<number, string[]> {
  const warnings = new Map<number, string[]>();
  const add = (index: number, text: string) => {
    warnings.set(index, [...(warnings.get(index) ?? []), text]);
  };
  const blocks = effectiveBlocks(rules, sun);
  const winners = rules.map((_, index) => blocks.filter((block) => block.rule === index));
  for (const index of hiddenRules(rules, blocks)) {
    if (!rules.slice(0, index + 1).some((r) => r.enabled && r.sun)) {
      add(index, "Never shows: rules above it cover all of its time.");
    }
  }
  rules.forEach((rule, lower) => {
    if (!rule.enabled) return;
    const periods = activeSpans(rule, sun);
    for (const [higher, won] of winners.slice(0, lower).entries()) {
      const shared = intersect(won, periods);
      if (!shared.length) continue;
      const name = rules[higher]?.name || "Untitled rule";
      const times = new Map<string, Weekday[]>();
      for (const span of shared) {
        const key = formatSpan(span);
        times.set(key, [...(times.get(key) ?? []), DAYS[span.day] ?? "mon"]);
      }
      const where = [...times].map(([time, days]) => `${describeDays(days)} ${time}`).join("; ");
      add(lower, `Overlaps “${name}” (${where}); “${name}” wins there.`);
    }
  });
  return warnings;
}

/** Percent of the day row for CSS positioning. */
export function percent(minutes: number): number {
  return (minutes / DAY_MINUTES) * 100;
}

/** Weekday index (0 = Mon) and minute of the day at `instant` in `timeZone`. */
export function zonedWeekMinute(instant: Date, timeZone: string): { day: number; minute: number } {
  const parts = new Intl.DateTimeFormat("en-GB", { timeZone, weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(instant);
  const part = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  const day = DAYS.indexOf(part("weekday").toLowerCase().slice(0, 3) as Weekday);
  return { day: Math.max(0, day), minute: Number(part("hour")) * 60 + Number(part("minute")) };
}

/** "HH:MM" of an ISO instant in `timeZone`. */
export function zonedTime(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en-GB", { timeZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(iso));
}
