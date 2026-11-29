/** Today's brightness profile for drawing, mirroring the server's step function. */

import type { BrightnessPoint } from "../../api/types";
import { DAY_MINUTES, toMinutes } from "./timeline";

export interface SunMinutes {
  /** Minutes after local midnight; null when the sun does not rise or set today. */
  readonly sunrise: number | null;
  readonly sunset: number | null;
  readonly polar: "day" | "night" | null;
}

export interface Level {
  readonly start: number;
  readonly end: number;
  readonly brightness: number;
}

/** Minute of the day a point applies from, or null if it cannot be placed today. */
export function pointMinute(point: BrightnessPoint, sun: SunMinutes | null): number | null {
  if (point.at === "time") return toMinutes(point.time);
  if (!sun) return null;
  const event = point.at === "sunrise" ? sun.sunrise : sun.sunset;
  if (event !== null) return Math.min(DAY_MINUTES - 1, Math.max(0, event + point.offset_min));
  return (sun.polar === "day") === (point.at === "sunrise") ? 0 : null;
}

/**
 * Levels across today: each point holds until the next; the last point of the day
 * carries over midnight into the morning. Without any placeable point, `fallback` all day.
 */
export function brightnessProfile(points: readonly BrightnessPoint[], sun: SunMinutes | null, fallback: number): Level[] {
  const placed = points
    .map((p) => ({ minute: pointMinute(p, sun), brightness: p.brightness }))
    .filter((p): p is { minute: number; brightness: number } => p.minute !== null)
    .sort((a, b) => a.minute - b.minute);
  const last = placed.at(-1);
  if (!last) return [{ start: 0, end: DAY_MINUTES, brightness: fallback }];
  const levels: Level[] = [];
  let level = last.brightness;
  let from = 0;
  for (const p of placed) {
    if (p.minute > from) levels.push({ start: from, end: p.minute, brightness: level });
    from = Math.max(from, p.minute);
    level = p.brightness;
  }
  levels.push({ start: from, end: DAY_MINUTES, brightness: level });
  return levels.reduce<Level[]>((out, l) => {
    const prev = out.at(-1);
    if (prev && prev.brightness === l.brightness) out[out.length - 1] = { ...prev, end: l.end };
    else out.push(l);
    return out;
  }, []);
}
