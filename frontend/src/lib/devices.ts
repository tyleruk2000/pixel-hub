/** Display targets in the UI: status lamps, labels, pairing codes, gestures, the paper look. */

import type { Assignment, OperatorEvent, DisplayTarget, TargetStatus, Technology } from "../api/types";

export type LampColour = "green" | "amber" | "red" | "off";

/** How each status reads on a lamp. Sleeping is nominal for e-paper: green, but not lit. */
export const STATUS_LAMP: Readonly<Record<TargetStatus, { readonly label: string; readonly colour: LampColour; readonly lit: boolean }>> = {
  online: { label: "Online", colour: "green", lit: true },
  sleeping: { label: "Sleeping", colour: "green", lit: false },
  offline: { label: "Offline", colour: "red", lit: true },
  pending: { label: "Pending", colour: "amber", lit: true },
  revoked: { label: "Revoked", colour: "off", lit: false },
};

const TECHNOLOGY: Readonly<Record<Technology, string>> = {
  led_matrix: "LED matrix",
  eink: "E-paper",
  lcd: "LCD",
  oled: "OLED",
  amoled: "AMOLED",
  browser: "Browser",
};

export function technologyLabel(technology: Technology): string {
  return TECHNOLOGY[technology];
}

/** "792×272", with the upright size when the display is mounted on its side. */
export function resolutionLabel(target: Pick<DisplayTarget, "capabilities" | "settings">): string {
  const { native_width: w, native_height: h } = target.capabilities;
  const sideways = target.settings.orientation === 90 || target.settings.orientation === 270;
  return sideways ? `${w}×${h} (upright ${h}×${w})` : `${w}×${h}`;
}

const CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
export const CODE_LENGTH = 6;

/** What a person typed, as the code devices show: `K7Q-M4R`. Unusable characters are dropped. */
export function formatCode(input: string): string {
  const chars = Array.from(input.toUpperCase())
    .filter((ch) => CODE_ALPHABET.includes(ch))
    .slice(0, CODE_LENGTH)
    .join("");
  return chars.length > 3 ? `${chars.slice(0, 3)}-${chars.slice(3)}` : chars;
}

export function codeComplete(code: string): boolean {
  return code.replace("-", "").length === CODE_LENGTH;
}

/** Wi-Fi signal as 0–4 bars (−50 dBm or better is full). */
export function signalBars(rssi: number | null): number {
  if (rssi === null) return 0;
  if (rssi >= -55) return 4;
  if (rssi >= -65) return 3;
  if (rssi >= -75) return 2;
  if (rssi >= -85) return 1;
  return 0;
}

export function assignmentLabel(
  assignment: DisplayTarget["assignment"],
  appName: (id: string) => string,
  playlistName: (id: string) => string,
): string {
  switch (assignment.kind) {
    case "weekly":
      return "Weekly schedule";
    case "schedule":
      return "Schedule";
    case "main":
      return "Follows main";
    case "app":
      return appName(assignment.app);
    case "playlist":
      return `Playlist: ${playlistName(assignment.playlist)}`;
  }
}

export function sameAssignment(a: Assignment, b: Assignment): boolean {
  if (a.kind === "app" && b.kind === "app") return a.app === b.app;
  if (a.kind === "playlist" && b.kind === "playlist") return a.playlist === b.playlist;
  if (a.kind === "weekly" && b.kind === "weekly") return JSON.stringify(a) === JSON.stringify(b);
  return a.kind === b.kind;
}

/** Targets grouped for the list: the main display's group first, then by group name. */
export function groupTargets(targets: readonly DisplayTarget[]): { readonly group: string; readonly targets: readonly DisplayTarget[] }[] {
  const groups = new Map<string, DisplayTarget[]>();
  for (const target of targets) {
    const list = groups.get(target.group) ?? [];
    list.push(target);
    groups.set(target.group, list);
  }
  return [...groups.entries()]
    .map(([group, list]) => ({ group, targets: list }))
    .sort((a, b) => {
      const mainA = a.targets.some((t) => t.kind === "main");
      const mainB = b.targets.some((t) => t.kind === "main");
      if (mainA !== mainB) return mainA ? -1 : 1;
      return a.group.localeCompare(b.group);
    });
}

export interface PointerSample {
  readonly x: number;
  readonly y: number;
  readonly t: number;
}

const TAP_MS = 300;
const LONG_PRESS_MS = 600;
const SLOP_PX = 16;
const SWIPE_PX = 48;

/**
 * A pointer press as the device protocol's gestures (§9.2 defaults), in the
 * display's own pixels: tap (short, still), long press (held, still), swipe
 * (moved at least 48 px). Anything else is not a gesture.
 */
export function gestureFrom(start: PointerSample, end: PointerSample): OperatorEvent | null {
  const dx = end.x - start.x;
  const dy = end.y - start.y;
  const distance = Math.hypot(dx, dy);
  const held = end.t - start.t;
  const x = Math.round(start.x);
  const y = Math.round(start.y);
  if (distance <= SLOP_PX) {
    if (held <= TAP_MS) return { kind: "tap", x, y };
    if (held >= LONG_PRESS_MS) return { kind: "long_press", x, y };
    return null;
  }
  if (distance < SWIPE_PX) return null;
  const direction = Math.abs(dx) >= Math.abs(dy) ? (dx < 0 ? "left" : "right") : dy < 0 ? "up" : "down";
  return { kind: "swipe", direction };
}

/** A pointer position on an element showing `width`×`height` pixels, in those pixels. */
export function toDisplayPixels(
  clientX: number,
  clientY: number,
  rect: Pick<DOMRect, "left" | "top" | "width" | "height">,
  width: number,
  height: number,
): { x: number; y: number } {
  const x = ((clientX - rect.left) / rect.width) * width;
  const y = ((clientY - rect.top) / rect.height) * height;
  return { x: Math.min(width - 1, Math.max(0, x)), y: Math.min(height - 1, Math.max(0, y)) };
}

/** E-paper tones: white pixels are the page, black pixels ink, greys between. */
export const PAPER: readonly [number, number, number] = [232, 228, 216];
export const INK: readonly [number, number, number] = [32, 33, 36];

/** RGB888 as it looks on e-paper (luma mapped from ink to paper). */
export function paperize(rgb: Uint8Array): Uint8Array {
  const out = new Uint8Array(rgb.length);
  for (let i = 0; i < rgb.length; i += 3) {
    const luma = (0.299 * (rgb[i] ?? 0) + 0.587 * (rgb[i + 1] ?? 0) + 0.114 * (rgb[i + 2] ?? 0)) / 255;
    out[i] = Math.round(INK[0] + (PAPER[0] - INK[0]) * luma);
    out[i + 1] = Math.round(INK[1] + (PAPER[1] - INK[1]) * luma);
    out[i + 2] = Math.round(INK[2] + (PAPER[2] - INK[2]) * luma);
  }
  return out;
}

/** How long an e-paper emulation waits before showing a new frame (its minimum refresh). */
export function refreshDelayMs(minRefreshS: number, lastShownMs: number | null, nowMs: number): number {
  if (lastShownMs === null) return 0;
  return Math.max(0, lastShownMs + minRefreshS * 1000 - nowMs);
}

export function emulatorPath(targetId: string): string {
  return `/display/device/${targetId}`;
}

/** The look the emulator uses for a technology. */
export type ScreenLook = "led" | "paper" | "panel";

export function screenLook(technology: Technology): ScreenLook {
  if (technology === "led_matrix" || technology === "browser") return "led";
  if (technology === "eink") return "paper";
  return "panel";
}

export interface EmulatorSource {
  /** A managed display target. */
  readonly target?: string | undefined;
  /** Or a profile such as `eink-792x272`, previewed without a stored target. */
  readonly profile?: string | undefined;
  readonly app?: string | undefined;
  readonly orientation?: number | undefined;
}

/** Parses `?profile=&app=&o=` for profile previews on `/display/matrix`. */
export function emulatorQuery(search: string): EmulatorSource | null {
  const params = new URLSearchParams(search);
  const profile = params.get("profile");
  if (!profile) return null;
  const o = Number(params.get("o"));
  return {
    profile,
    app: params.get("app") ?? undefined,
    orientation: [0, 90, 180, 270].includes(o) && params.has("o") ? o : undefined,
  };
}
