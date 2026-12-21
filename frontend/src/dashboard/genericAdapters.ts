/** Project bounded numeric and tabular data from arbitrary app state. */

import { isObj, valueAt } from "./adapters";
import type { Options } from "./model";

export const MAX_SERIES_POINTS = 120;
export const MAX_DATA_ROWS = 24;
const MAX_PATH_LENGTH = 120;
const MAX_LABEL_LENGTH = 120;

function finite(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function optionPath(options: Options, key: string): string {
  const path = options[key];
  return typeof path === "string" && path.length <= MAX_PATH_LENGTH ? path.trim() : "";
}

function seriesAt(state: unknown, options: Options): readonly unknown[] {
  const path = optionPath(options, "path");
  const value = path ? valueAt(state, path) : undefined;
  return Array.isArray(value) ? value : [];
}

/** Array paths for the editor's suggestions; the user can also type a path. */
export function arrayPaths(state: unknown, path = "", depth = 0, found: string[] = []): string[] {
  if (found.length >= 80 || depth > 5) return found;
  if (Array.isArray(state)) {
    if (path) found.push(path);
    state.slice(0, 3).forEach((item, index) => arrayPaths(item, path ? `${path}.${index}` : `${index}`, depth + 1, found));
  } else if (isObj(state)) {
    for (const [key, value] of Object.entries(state)) {
      arrayPaths(value, path ? `${path}.${key}` : key, depth + 1, found);
    }
  }
  return found;
}

function boundedLimit(value: unknown, fallback: number, max: number): number {
  return Math.max(1, Math.min(max, Math.trunc(finite(value) ?? fallback)));
}

/** A plot fraction clamped to the range; scaling keeps even extreme finite numbers safe. */
export function fractionAt(value: number, min: number, max: number): number {
  if (min === max) return 0.5;
  if (value <= min) return 0;
  if (value >= max) return 1;
  const span = max - min;
  if (Number.isFinite(span)) return (value - min) / span;
  const scale = Math.max(Math.abs(min), Math.abs(max));
  return (value / scale - min / scale) / (max / scale - min / scale);
}

export function meterData(state: unknown, options: Options) {
  const path = optionPath(options, "path");
  const value = path ? finite(valueAt(state, path)) : null;
  const min = finite(options.min) ?? 0;
  const max = finite(options.max) ?? 100;
  if (value === null || min >= max) return null;
  return { value, min, max, fraction: fractionAt(value, min, max) };
}

export function chartData(state: unknown, options: Options) {
  const path = optionPath(options, "value_path");
  const values = seriesAt(state, options).slice(-boundedLimit(options.limit, 48, MAX_SERIES_POINTS))
    .map((item) => finite(path ? valueAt(item, path) : item));
  const readings = values.filter((value): value is number => value !== null);
  if (readings.length === 0) return null;
  const lowest = Math.min(...readings);
  const highest = Math.max(...readings);
  const zeroBase = options.view === "bar";
  const min = finite(options.min) ?? (zeroBase ? Math.min(lowest, 0) : lowest);
  const max = finite(options.max) ?? (zeroBase ? Math.max(highest, 0) : highest);
  if (min > max) return null;
  return { values, min, max, count: readings.length, latest: values.at(-1) ?? null };
}

type Scalar = string | number | boolean;
type Tone = "good" | "warn" | "bad" | "neutral";
interface RowStatus {
  readonly text: string;
  readonly tone: Tone;
}

function scalar(value: unknown): Scalar | null {
  if (typeof value === "string") return value.trim().slice(0, MAX_LABEL_LENGTH) || null;
  return typeof value === "boolean" ? value : finite(value);
}

function rowStatus(value: unknown): RowStatus | null {
  const status = scalar(value);
  if (status === null) return null;
  const text = String(status);
  const normalized = text.toLowerCase();
  if (["ok", "good", "online", "connected", "healthy", "up", "active", "true"].includes(normalized)) {
    return { text, tone: "good" };
  }
  if (["warning", "warn", "degraded", "stale", "pending"].includes(normalized)) {
    return { text, tone: "warn" };
  }
  if (["error", "fault", "failed", "offline", "disconnected", "down", "false"].includes(normalized)) {
    return { text, tone: "bad" };
  }
  return { text, tone: "neutral" };
}

export interface DataRow {
  readonly index: number;
  readonly label: Scalar | null;
  readonly value: Scalar | null;
  readonly status: RowStatus | null;
}

export function listData(state: unknown, options: Options): DataRow[] {
  const labelPath = optionPath(options, "label_path");
  const valuePath = optionPath(options, "value_path");
  const statusPath = optionPath(options, "status_path");
  const rows = seriesAt(state, options).slice(0, boundedLimit(options.limit, 8, MAX_DATA_ROWS));
  return rows.flatMap((row, index) => {
    const label = scalar(labelPath ? valueAt(row, labelPath) : row);
    const value = valuePath ? scalar(valueAt(row, valuePath)) : null;
    const status = statusPath ? rowStatus(valueAt(row, statusPath)) : null;
    return label === null && value === null && status === null ? [] : [{ index, label, value, status }];
  });
}
