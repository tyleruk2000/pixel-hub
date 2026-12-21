/** Emulator view options and their URL query representation. */

import { MAX_ZOOM, type Zoom } from "./layout";

export type LedShape = "square" | "round";

export interface DisplayOptions {
  readonly zoom: Zoom;
  readonly led: LedShape;
  /** Dark gap between LEDs (pixel-pitch simulation). */
  readonly gap: boolean;
  readonly glow: boolean;
  /** Lines on 64-pixel panel boundaries. */
  readonly grid: boolean;
  /** Local preview brightness, 0–100, applied on top of the server's. */
  readonly brightness: number;
  /** `false` is kiosk mode: no control bar at all. */
  readonly controls: boolean;
}

export const DEFAULT_OPTIONS: DisplayOptions = {
  zoom: "fit",
  led: "round",
  gap: true,
  glow: false,
  grid: false,
  brightness: 100,
  controls: true,
};

const TRUE = new Set(["1", "true", "on", "yes"]);
const FALSE = new Set(["0", "false", "off", "no"]);

function parseBool(raw: string | null, fallback: boolean): boolean {
  if (raw === null) return fallback;
  const value = raw.trim().toLowerCase();
  if (TRUE.has(value)) return true;
  if (FALSE.has(value)) return false;
  return fallback;
}

function parseInteger(raw: string | null, min: number, max: number): number | null {
  if (raw === null || !/^\s*\d+\s*$/.test(raw)) return null;
  return Math.min(max, Math.max(min, Number(raw)));
}

function parseZoom(raw: string | null): Zoom {
  if (raw === null || raw.trim().toLowerCase() === "fit") return "fit";
  return parseInteger(raw, 1, MAX_ZOOM) ?? DEFAULT_OPTIONS.zoom;
}

function parseLed(raw: string | null): LedShape {
  const value = raw?.trim().toLowerCase();
  return value === "square" || value === "round" ? value : DEFAULT_OPTIONS.led;
}

export function parseOptions(search: string): DisplayOptions {
  const params = new URLSearchParams(search);
  return {
    zoom: parseZoom(params.get("zoom")),
    led: parseLed(params.get("led")),
    gap: parseBool(params.get("gap"), DEFAULT_OPTIONS.gap),
    glow: parseBool(params.get("glow"), DEFAULT_OPTIONS.glow),
    grid: parseBool(params.get("grid"), DEFAULT_OPTIONS.grid),
    brightness: parseInteger(params.get("brightness"), 0, 100) ?? DEFAULT_OPTIONS.brightness,
    controls: parseBool(params.get("controls"), DEFAULT_OPTIONS.controls),
  };
}

function encode(value: DisplayOptions[keyof DisplayOptions]): string {
  if (typeof value === "boolean") return value ? "1" : "0";
  return String(value);
}

/**
 * Writes `options` into `search`, keeping unrelated parameters. Options at
 * their default are removed so bookmarked URLs stay short.
 */
export function serializeOptions(search: string, options: DisplayOptions): string {
  const params = new URLSearchParams(search);
  for (const key of Object.keys(DEFAULT_OPTIONS) as (keyof DisplayOptions)[]) {
    const value = options[key];
    if (value === DEFAULT_OPTIONS[key]) params.delete(key);
    else params.set(key, encode(value));
  }
  const result = params.toString();
  return result ? `?${result}` : "";
}

/** Optional framebuffer size override (`?w=64&h=32`) forwarded to the stream. */
export function parseStreamSize(search: string): { width?: number; height?: number } {
  const params = new URLSearchParams(search);
  const width = parseInteger(params.get("w"), 1, 1024);
  const height = parseInteger(params.get("h"), 1, 1024);
  return { ...(width !== null && { width }), ...(height !== null && { height }) };
}
