/** Dashboard themes and accents; the colours are tokens in dashboard.css. */

import type { Accent, Density, Theme } from "./model";

export interface ThemeInfo {
  readonly id: Theme;
  readonly name: string;
  readonly description: string;
  readonly scheme: "dark" | "light";
}

export const THEMES: readonly ThemeInfo[] = [
  { id: "instrument", name: "Instrument", description: "Near-black panels with hairline edges", scheme: "dark" },
  { id: "oled", name: "OLED black", description: "True black, no panel fill: for OLED and always-on screens", scheme: "dark" },
  { id: "paper", name: "Paper", description: "Ink on light paper, for bright rooms and e-ink tablets", scheme: "light" },
  { id: "amber", name: "Amber terminal", description: "Amber on black, monochrome", scheme: "dark" },
];

export const ACCENTS: readonly { readonly id: Accent; readonly name: string }[] = [
  { id: "amber", name: "Amber" },
  { id: "green", name: "Green" },
  { id: "cyan", name: "Cyan" },
  { id: "red", name: "Red" },
  { id: "violet", name: "Violet" },
  { id: "ink", name: "Ink" },
];

export const DENSITIES: readonly { readonly id: Density; readonly name: string }[] = [
  { id: "comfortable", name: "Comfortable" },
  { id: "compact", name: "Compact" },
];

/** Every colour token each theme must define (checked by a test against the CSS). */
export const THEME_TOKENS = [
  "--bg",
  "--panel",
  "--panel-2",
  "--line",
  "--line-strong",
  "--ink",
  "--dim",
  "--faint",
  "--accent-amber",
  "--good",
  "--warn",
  "--bad",
  "--sim",
  "--rain",
  "--cyan",
] as const;
