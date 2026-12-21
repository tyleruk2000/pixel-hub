/** The widget catalogue: what the editor offers and what the runtime draws. */

import type { ComponentType } from "react";
import { DEFAULT_STACK_INTERVAL_S, MAX_STACK_INTERVAL_S, MIN_STACK_INTERVAL_S, SYSTEM_SOURCE, type Options } from "../model";
import { AnalogClock, DigitalClock, WordClock, WorldClocks } from "./clocks";
import type { WidgetProps } from "./context";
import { EnergyFlow } from "./energy";
import { AppFrame } from "./Frame";
import { GENERIC_WIDGETS } from "./genericSpecs";
import { MapWidget } from "./map";
import { Note, SunMoon, SystemHealth, Tiles, Timer, Value } from "./misc";
import { Stack } from "./stack";
import {
  Aircraft, AirportBoard, AprsStations, FormulaOne, HfBands, IRacingTelemetry,
  MeshtasticNodes, RailDepartures, SatellitePasses, TflDepartures,
} from "./rich";
import { WeatherDays, WeatherHourly, WeatherNow } from "./weather";

export type Category = "Clocks" | "Weather and sky" | "Home and system" | "Data" | "Apps";
export const CATEGORIES: readonly Category[] = ["Clocks", "Weather and sky", "Home and system", "Data", "Apps"];

export type FieldKind = "text" | "textarea" | "number" | "toggle" | "select" | "zones" | "path" | "array-path";

export interface Field {
  readonly key: string;
  readonly label: string;
  readonly kind: FieldKind;
  readonly hint?: string;
  readonly choices?: readonly { readonly value: string; readonly label: string }[];
  readonly min?: number;
  readonly max?: number;
  readonly integer?: boolean;
  readonly optional?: boolean;
}

/** Which app a widget reads: one fixed app, any app the owner picks, or none. */
export type Binding = { readonly kind: "none" } | { readonly kind: "fixed"; readonly app: string } | { readonly kind: "any" };

export interface WidgetSpec {
  readonly type: string;
  readonly name: string;
  readonly category: Category;
  readonly description: string;
  readonly binding: Binding;
  readonly size: { readonly w: number; readonly h: number };
  readonly min: { readonly w: number; readonly h: number };
  readonly fields: readonly Field[];
  readonly defaults: Options;
  readonly component: ComponentType<WidgetProps>;
  /** Draws edge to edge: no title strip unless the owner gives it a title. */
  readonly bare?: boolean;
}

const NONE: Binding = { kind: "none" };
const ZONE_FIELD: Field = { key: "zone", label: "Time zone", kind: "text", hint: "An IANA zone such as Europe/Paris; empty uses PixelHub's." };

export const WIDGETS: readonly WidgetSpec[] = [
  {
    type: "clock.digital",
    name: "Digital clock",
    category: "Clocks",
    description: "Large time with the date.",
    binding: NONE,
    size: { w: 4, h: 3 },
    min: { w: 2, h: 1 },
    fields: [{ key: "seconds", label: "Show seconds", kind: "toggle" }, ZONE_FIELD],
    defaults: { seconds: true },
    component: DigitalClock,
    bare: true,
  },
  {
    type: "clock.analog",
    name: "Analog clock",
    category: "Clocks",
    description: "A dial with hour, minute and second hands.",
    binding: NONE,
    size: { w: 3, h: 3 },
    min: { w: 1, h: 1 },
    fields: [{ key: "seconds", label: "Second hand", kind: "toggle" }, ZONE_FIELD],
    defaults: { seconds: true },
    component: AnalogClock,
    bare: true,
  },
  {
    type: "clock.word",
    name: "Word clock",
    category: "Clocks",
    description: "The time in words, to the nearest five minutes.",
    binding: NONE,
    size: { w: 5, h: 4 },
    min: { w: 3, h: 2 },
    fields: [ZONE_FIELD],
    defaults: {},
    component: WordClock,
    bare: true,
  },
  {
    type: "clock.world",
    name: "World clocks",
    category: "Clocks",
    description: "Cities from the World clocks app, or zones you list here.",
    binding: { kind: "fixed", app: "world_clocks" },
    size: { w: 4, h: 3 },
    min: { w: 2, h: 2 },
    fields: [{ key: "zones", label: "Zones", kind: "zones", hint: "One per line: UTC, local or an IANA zone. Empty uses the app's cities." }],
    defaults: {},
    component: WorldClocks,
  },
  {
    type: "weather.now",
    name: "Weather now",
    category: "Weather and sky",
    description: "Temperature, conditions, wind and humidity.",
    binding: { kind: "fixed", app: "weather" },
    size: { w: 4, h: 3 },
    min: { w: 2, h: 2 },
    fields: [],
    defaults: {},
    component: WeatherNow,
  },
  {
    type: "weather.hourly",
    name: "Hourly forecast",
    category: "Weather and sky",
    description: "Temperature over the chance of rain for the next hours.",
    binding: { kind: "fixed", app: "weather" },
    size: { w: 6, h: 3 },
    min: { w: 3, h: 2 },
    fields: [{ key: "hours", label: "Hours", kind: "number", min: 6, max: 48 }],
    defaults: { hours: 24 },
    component: WeatherHourly,
  },
  {
    type: "weather.days",
    name: "Daily forecast",
    category: "Weather and sky",
    description: "Highs, lows and rain for the coming days.",
    binding: { kind: "fixed", app: "weather" },
    size: { w: 5, h: 2 },
    min: { w: 2, h: 2 },
    fields: [{ key: "days", label: "Days", kind: "number", min: 1, max: 7 }],
    defaults: { days: 5 },
    component: WeatherDays,
  },
  {
    type: "sun.moon",
    name: "Sun and moon",
    category: "Weather and sky",
    description: "The sun's path today, daylight and the moon's phase.",
    binding: { kind: "fixed", app: "sun_moon" },
    size: { w: 3, h: 3 },
    min: { w: 2, h: 2 },
    fields: [],
    defaults: {},
    component: SunMoon,
  },
  {
    type: "energy.flow",
    name: "Energy flow",
    category: "Home and system",
    description: "Follow solar, battery, grid and house power through a live flow diagram.",
    binding: { kind: "fixed", app: "energy" },
    size: { w: 5, h: 4 },
    min: { w: 3, h: 2 },
    fields: [],
    defaults: {},
    component: EnergyFlow,
  },
  {
    type: "tiles.grid",
    name: "Tiles",
    category: "Home and system",
    description: "Home Assistant, MQTT and pushed values from the Tiles app.",
    binding: { kind: "fixed", app: "tiles" },
    size: { w: 4, h: 2 },
    min: { w: 2, h: 1 },
    fields: [{ key: "page", label: "Tiles page", kind: "number", min: 0, max: 7, hint: "0 is the first page of the Tiles app." }],
    defaults: { page: 0 },
    component: Tiles,
  },
  {
    type: "system.health",
    name: "PixelHub health",
    category: "Home and system",
    description: "CPU, memory, disk and uptime of the machine PixelHub runs on.",
    binding: { kind: "fixed", app: SYSTEM_SOURCE },
    size: { w: 3, h: 2 },
    min: { w: 2, h: 2 },
    fields: [],
    defaults: {},
    component: SystemHealth,
  },
  {
    type: "timer",
    name: "Timer",
    category: "Home and system",
    description: "The Timers app with Start, Pause and Reset buttons.",
    binding: { kind: "fixed", app: "timers" },
    size: { w: 3, h: 3 },
    min: { w: 2, h: 2 },
    fields: [],
    defaults: {},
    component: Timer,
  },
  {
    type: "value",
    name: "Value",
    category: "Data",
    description: "Any number or word from an app's data, with a trend line.",
    binding: { kind: "any" },
    size: { w: 3, h: 2 },
    min: { w: 1, h: 1 },
    fields: [
      { key: "path", label: "Value", kind: "path" },
      { key: "label", label: "Label", kind: "text" },
      { key: "unit", label: "Unit", kind: "text" },
      { key: "decimals", label: "Decimals", kind: "number", min: 0, max: 4 },
    ],
    defaults: { decimals: 0 },
    component: Value,
  },
  ...GENERIC_WIDGETS,
  {
    type: "stack",
    name: "Smart stack",
    category: "Data",
    description: "Rotate several widgets in one grid cell.",
    binding: NONE,
    size: { w: 5, h: 4 },
    min: { w: 3, h: 3 },
    fields: [{
      key: "interval_s", label: "Seconds per widget", kind: "number",
      min: MIN_STACK_INTERVAL_S, max: MAX_STACK_INTERVAL_S, integer: true,
    }],
    defaults: { interval_s: DEFAULT_STACK_INTERVAL_S },
    component: Stack,
  },
  {
    type: "note",
    name: "Note",
    category: "Data",
    description: "Your own text: a reminder, a Wi-Fi name, a welcome.",
    binding: NONE,
    size: { w: 3, h: 2 },
    min: { w: 1, h: 1 },
    fields: [
      { key: "text", label: "Text", kind: "textarea" },
      {
        key: "size",
        label: "Size",
        kind: "select",
        choices: [
          { value: "normal", label: "Normal" },
          { value: "large", label: "Large" },
        ],
      },
    ],
    defaults: { text: "", size: "normal" },
    component: Note,
  },
  {
    type: "map",
    name: "Map",
    category: "Data",
    description: "Plot positions from an app on a bundled map.",
    binding: { kind: "any" },
    size: { w: 6, h: 4 },
    min: { w: 2, h: 2 },
    fields: [
      { key: "pointsPath", label: "Positions path", kind: "text", hint: "Path to a list or one position. Leave blank to use the app default." },
      { key: "latitudePath", label: "Latitude path", kind: "text", hint: "Relative to each position. Defaults to latitude." },
      { key: "longitudePath", label: "Longitude path", kind: "text", hint: "Relative to each position. Defaults to longitude." },
      { key: "labelPath", label: "Marker label path", kind: "text", hint: "Relative to each position. Optional." },
      { key: "view", label: "Map view", kind: "select", choices: [
        { value: "fit", label: "Fit positions" }, { value: "world", label: "Whole world" },
      ] },
      { key: "connect", label: "Connect positions in order", kind: "toggle" },
    ],
    defaults: { view: "fit", connect: false },
    component: MapWidget,
  },
  {
    type: "aircraft",
    name: "Nearby aircraft",
    category: "Apps",
    description: "The nearest aircraft, a radar scope or a traffic list.",
    binding: { kind: "fixed", app: "aircraft" },
    size: { w: 6, h: 4 },
    min: { w: 2, h: 2 },
    fields: [{
      key: "view", label: "View", kind: "select",
      choices: [
        { value: "card", label: "Nearest aircraft" },
        { value: "radar", label: "Radar scope" },
        { value: "list", label: "Aircraft list" },
      ],
    }],
    defaults: { view: "card" },
    component: Aircraft,
  },
  {
    type: "airport.board",
    name: "Airport board",
    category: "Apps",
    description: "Scheduled or observed arrivals and departures at your airport.",
    binding: { kind: "fixed", app: "airport_board" },
    size: { w: 6, h: 4 },
    min: { w: 3, h: 2 },
    fields: [
      {
        key: "direction", label: "Flights", kind: "select",
        choices: [
          { value: "both", label: "Arrivals and departures" },
          { value: "arrivals", label: "Arrivals" },
          { value: "departures", label: "Departures" },
        ],
      },
      {
        key: "source", label: "Data", kind: "select",
        choices: [
          { value: "auto", label: "Schedule when available" },
          { value: "scheduled", label: "Published schedule" },
          { value: "live", label: "Observed aircraft" },
        ],
      },
    ],
    defaults: { direction: "both", source: "auto" },
    component: AirportBoard,
  },
  {
    type: "rail.departures",
    name: "UK rail departures",
    category: "Apps",
    description: "Station times, platforms, and rail service updates.",
    binding: { kind: "fixed", app: "uk_rail" },
    size: { w: 6, h: 4 },
    min: { w: 3, h: 2 },
    fields: [{ key: "station", label: "Station number", kind: "number", min: 1, max: 4, hint: "1 is the first station configured in the UK Rail app." }],
    defaults: { station: 1 },
    component: RailDepartures,
  },
  {
    type: "tfl.departures",
    name: "TfL departures",
    category: "Apps",
    description: "Arrivals at your stop, or line status when no stops are configured.",
    binding: { kind: "fixed", app: "tfl" },
    size: { w: 5, h: 3 },
    min: { w: 2, h: 2 },
    fields: [{ key: "stop", label: "Stop number", kind: "number", min: 1, max: 6, hint: "1 is the first stop configured in the TfL app." }],
    defaults: { stop: 1 },
    component: TflDepartures,
  },
  {
    type: "f1",
    name: "Formula 1",
    category: "Apps",
    description: "Session countdown, standings and live or replay race classification.",
    binding: { kind: "fixed", app: "f1" },
    size: { w: 6, h: 4 },
    min: { w: 3, h: 2 },
    fields: [
      {
        key: "view", label: "View", kind: "select",
        choices: [
          { value: "auto", label: "Automatic" },
          { value: "countdown", label: "Session countdown" },
          { value: "standings", label: "Standings" },
          { value: "leaderboard", label: "Leaderboard" },
        ],
      },
      {
        key: "standings", label: "Standings", kind: "select",
        choices: [{ value: "drivers", label: "Drivers" }, { value: "constructors", label: "Constructors" }],
      },
    ],
    defaults: { view: "auto", standings: "drivers" },
    component: FormulaOne,
  },
  {
    type: "satellite.passes",
    name: "Satellite passes",
    category: "Weather and sky",
    description: "The next predicted pass and its path across the sky.",
    binding: { kind: "fixed", app: "satellites" },
    size: { w: 5, h: 4 },
    min: { w: 2, h: 2 },
    fields: [],
    defaults: {},
    component: SatellitePasses,
  },
  {
    type: "hf.bands",
    name: "HF bands",
    category: "Apps",
    description: "Estimated day and night propagation, solar flux, and the Kp index.",
    binding: { kind: "fixed", app: "hf-conditions" },
    size: { w: 4, h: 4 },
    min: { w: 2, h: 2 },
    fields: [],
    defaults: {},
    component: HfBands,
  },
  {
    type: "aprs.stations",
    name: "APRS stations",
    category: "Apps",
    description: "Heard callsigns, distance, and packet counts.",
    binding: { kind: "fixed", app: "aprs" },
    size: { w: 4, h: 3 },
    min: { w: 2, h: 2 },
    fields: [],
    defaults: {},
    component: AprsStations,
  },
  {
    type: "meshtastic.nodes",
    name: "Meshtastic nodes",
    category: "Apps",
    description: "Heard nodes, signal, battery level, and hops.",
    binding: { kind: "fixed", app: "meshtastic" },
    size: { w: 5, h: 3 },
    min: { w: 2, h: 2 },
    fields: [],
    defaults: {},
    component: MeshtasticNodes,
  },
  {
    type: "iracing.telemetry",
    name: "iRacing telemetry",
    category: "Apps",
    description: "Gear, speed, RPM, pedals, lap timing, and fuel.",
    binding: { kind: "fixed", app: "iracing" },
    size: { w: 6, h: 4 },
    min: { w: 3, h: 2 },
    fields: [],
    defaults: {},
    component: IRacingTelemetry,
  },
  {
    type: "frame",
    name: "App screen",
    category: "Apps",
    description: "Any app as its own screen, drawn by PixelHub at the widget's size.",
    binding: { kind: "any" },
    size: { w: 6, h: 4 },
    min: { w: 2, h: 1 },
    fields: [
      {
        key: "look",
        label: "Look",
        kind: "select",
        choices: [
          { value: "screen", label: "Colour screen" },
          { value: "led", label: "LED matrix" },
        ],
      },
    ],
    defaults: { look: "screen" },
    component: AppFrame,
    bare: true,
  },
];

const BY_TYPE = new Map(WIDGETS.map((spec) => [spec.type, spec]));

export function widgetSpec(type: string): WidgetSpec | undefined {
  return BY_TYPE.get(type);
}

/** The app a new widget of this kind reads by default. */
export function defaultApp(spec: WidgetSpec, installed: readonly string[]): string | null {
  if (spec.binding.kind === "fixed") return spec.binding.app;
  if (spec.binding.kind === "any") return installed.find((a) => a !== "clock") ?? installed[0] ?? null;
  return null;
}

/** A palette shortcut binds a normal App screen. It never changes the saved widget type. */
export function paletteSpec(value: string): WidgetSpec | undefined {
  if (!value.startsWith("app:")) return widgetSpec(value);
  const frame = widgetSpec("frame");
  const app = value.slice(4);
  return frame && app && !app.startsWith("@") ? { ...frame, binding: { kind: "fixed", app } } : undefined;
}

/** Untitled frames need distinct names when moving multiple apps or editing a stack. */
export function editorName(
  widget: { readonly type: string; readonly app?: string | null; readonly title?: string | null },
  apps: readonly { readonly id: string; readonly name: string }[],
): string {
  if (widget.title) return widget.title;
  if (widget.type === "frame" && widget.app) return apps.find((a) => a.id === widget.app)?.name ?? widget.app;
  return widgetSpec(widget.type)?.name ?? widget.type;
}
