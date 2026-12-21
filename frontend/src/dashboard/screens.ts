/** Screens the editor previews a dashboard on. */

import { orientationFor } from "./grid";
import type { Orientation } from "./model";

export interface Screen {
  readonly id: string;
  readonly name: string;
  readonly width: number;
  readonly height: number;
}

export const SCREENS: readonly Screen[] = [
  { id: "monitor", name: "Monitor 16:9 · 1920×1080", width: 1920, height: 1080 },
  { id: "ultrawide", name: "Ultrawide 21:9 · 2560×1080", width: 2560, height: 1080 },
  { id: "tablet", name: "Tablet 4:3 · 1024×768", width: 1024, height: 768 },
  { id: "lcd", name: "ESP32 LCD · 800×480", width: 800, height: 480 },
  { id: "tablet-upright", name: "Tablet upright · 768×1024", width: 768, height: 1024 },
  { id: "phone", name: "Phone upright · 390×844", width: 390, height: 844 },
  { id: "monitor-upright", name: "Monitor upright · 1080×1920", width: 1080, height: 1920 },
];

export const DEFAULT_SCREEN = SCREENS[0] as Screen;

export function screenOrientation(screen: Screen): Orientation {
  return orientationFor(screen.width, screen.height);
}

/** The screen to switch to for an orientation: the current one if it matches. */
export function screenFor(current: Screen, orientation: Orientation): Screen {
  if (screenOrientation(current) === orientation) return current;
  return SCREENS.find((s) => s.id === (orientation === "portrait" ? "phone" : "monitor")) ?? current;
}
