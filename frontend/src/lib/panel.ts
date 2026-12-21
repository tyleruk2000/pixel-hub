/** LED panel (HUB75) settings helpers: presets, derived size, client-side checks, labels. */

import type { DriverState, HardwareMapping, PanelSettings } from "../api/types";

export const MAX_TOTAL = 512;

/** Parallel chains each mapping wires up (mirrors `MAX_PARALLEL` in settings.py). */
export const MAX_PARALLEL: Readonly<Record<HardwareMapping, number>> = {
  "adafruit-hat": 1,
  "adafruit-hat-pwm": 1,
  regular: 3,
};

export const MAPPINGS: readonly { readonly value: HardwareMapping; readonly label: string }[] = [
  { value: "adafruit-hat", label: "Adafruit Bonnet / HAT" },
  { value: "adafruit-hat-pwm", label: "Adafruit, GPIO4–18 flicker mod" },
  { value: "regular", label: "Direct wiring (regular)" },
];

export const ROW_ADDRESS_TYPES: readonly string[] = [
  "Direct (default)",
  "AB addressed (some 64×64)",
  "Direct row select",
  "ABC addressed",
  "ABC shift + DE direct",
  "Test row select",
];

export interface Preset {
  readonly id: string;
  readonly label: string;
  readonly detail: string;
  readonly settings: Omit<PanelSettings, "enabled" | "colour">;
}

/** The server's defaults: the reference build. */
const driverDefaults: Preset["settings"] = {
  hardware_mapping: "adafruit-hat",
  rows: 64,
  cols: 64,
  chain_length: 2,
  parallel: 1,
  gpio_slowdown: 2,
  panel_type: "",
  row_address_type: 0,
  multiplexing: 0,
  pwm_bits: 11,
  pwm_lsb_nanoseconds: 130,
  led_rgb_sequence: "RGB",
  disable_hardware_pulsing: false,
};

export const PRESETS: readonly Preset[] = [
  {
    id: "reference",
    label: "Adafruit Bonnet + 2× 64×64 P2.5",
    detail: "The reference build: Pi Zero 2 W, bonnet, two Waveshare panels chained.",
    settings: driverDefaults,
  },
  {
    id: "bonnet-pwm",
    label: "Bonnet with flicker mod + 2× 64×64",
    detail: "GPIO4–GPIO18 bridged on the bonnet; on-board audio must be off.",
    settings: { ...driverDefaults, hardware_mapping: "adafruit-hat-pwm" },
  },
  {
    id: "single-64x32",
    label: "Adafruit Bonnet + 1× 64×32",
    detail: "A single common 64×32 panel.",
    settings: { ...driverDefaults, rows: 32, chain_length: 1 },
  },
];

/** The preset these settings match, if any (colour and on/off are ignored). */
export function matchingPreset(settings: PanelSettings): Preset | null {
  return PRESETS.find((p) => (Object.keys(p.settings) as (keyof Preset["settings"])[]).every((k) => p.settings[k] === settings[k])) ?? null;
}

export function applyPreset(settings: PanelSettings, preset: Preset): PanelSettings {
  return { ...settings, ...preset.settings };
}

/** Wired size: panels chained side by side, parallel chains stacked. */
export function panelSize(s: Pick<PanelSettings, "rows" | "cols" | "chain_length" | "parallel">): { width: number; height: number } {
  return { width: s.cols * s.chain_length, height: s.rows * s.parallel };
}

/** The first problem the server would reject, phrased for the form; null if none. */
export function panelError(s: PanelSettings): string | null {
  const ints: [string, number, number, number][] = [
    ["Panel rows", s.rows, 8, 64],
    ["Panel columns", s.cols, 16, 256],
    ["Chained panels", s.chain_length, 1, 16],
    ["Parallel chains", s.parallel, 1, 3],
    ["Multiplexing", s.multiplexing, 0, 30],
    ["PWM LSB time", s.pwm_lsb_nanoseconds, 50, 3000],
  ];
  for (const [name, value, min, max] of ints) {
    if (!Number.isInteger(value) || value < min || value > max) return `${name} must be a whole number from ${min} to ${max}.`;
  }
  if (s.rows % 2 !== 0) return "Panel rows must be even.";
  const limit = MAX_PARALLEL[s.hardware_mapping];
  if (s.parallel > limit) return `This wiring drives ${limit} chain${limit === 1 ? "" : "s"}; parallel ${s.parallel} is not possible.`;
  const { width, height } = panelSize(s);
  if (width > MAX_TOTAL || height > MAX_TOTAL) return `${width}×${height} is too large; at most ${MAX_TOTAL} pixels each way.`;
  return null;
}

const FIELD_LABELS: Readonly<Record<string, string>> = {
  enabled: "output switched on",
  hardware_mapping: "wiring",
  rows: "panel rows",
  cols: "panel columns",
  chain_length: "chained panels",
  parallel: "parallel chains",
  gpio_slowdown: "GPIO slowdown",
  panel_type: "panel type",
  row_address_type: "row addressing",
  multiplexing: "multiplexing",
  pwm_bits: "PWM bits",
  pwm_lsb_nanoseconds: "PWM LSB time",
  led_rgb_sequence: "colour order",
  disable_hardware_pulsing: "hardware pulsing",
};

export function restartSummary(reasons: readonly string[]): string {
  return reasons.map((r) => FIELD_LABELS[r] ?? r.replaceAll("_", " ")).join(", ");
}

export const DRIVER_LABEL: Readonly<Record<DriverState, string>> = {
  running: "Running",
  disabled: "Off",
  not_installed: "Not installed",
  error: "Fault",
};

const TONES: Readonly<Record<DriverState, "ok" | "degraded" | "failed" | "off">> = {
  running: "ok",
  disabled: "off",
  not_installed: "degraded",
  error: "failed",
};

export function driverTone(state: DriverState): "ok" | "degraded" | "failed" | "off" {
  return TONES[state];
}
