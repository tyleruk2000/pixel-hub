/** Display helpers for local times and the server's dated schedule. */
import type { WeekPreview } from "../../api/schedule";
import type { ScheduleRule, SunToday, Weekday } from "../../api/types";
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

export function toMinutes(time: string): number {
  const [h, m] = time.split(":").map(Number);
  return (h ?? 0) * 60 + (m ?? 0);
}

export function formatMinutes(minutes: number): string {
  const m = ((Math.round(minutes) % DAY_MINUTES) + DAY_MINUTES) % DAY_MINUTES;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

export function sunMinutes(sun: SunToday | null, timeZone: string): SunMinutes | null {
  if (!sun) return null;
  const minute = (iso: string | null) => (iso ? toMinutes(zonedTime(iso, timeZone)) : null);
  return { sunrise: minute(sun.sunrise), sunset: minute(sun.sunset), polar: sun.polar };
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

/** The server reports every losing rule within a block, including night mode wins. */
export function previewWarnings(plan: WeekPreview | null, rules: readonly ScheduleRule[]) {
  const warnings = new Map<number, string[]>();
  const shown = new Set<number>();
  if (!plan) return warnings;
  for (const [i, day] of plan.days.entries()) {
    for (const block of day.blocks) {
      if (block.rule !== null) shown.add(block.rule);
      const winner = block.rule === null ? "Night mode" : rules[block.rule]?.name || "Untitled rule";
      for (const index of block.overrides) {
        const list = warnings.get(index) ?? [];
        list.push(`${DAY_SHORT[DAYS[i] ?? "mon"]} ${block.start}–${block.end} · ${winner} takes priority.`);
        warnings.set(index, list);
      }
    }
  }
  for (const [index, lines] of warnings) {
    if (!shown.has(index)) lines.unshift("Other content covers this rule all week.");
  }
  return warnings;
}
