import { MAX_DATA_ROWS, MAX_SERIES_POINTS } from "../genericAdapters";
import type { Field, WidgetSpec } from "./catalogue";
import { DataChart, DataList, Meter } from "./generic";

const UNIT: Field = { key: "unit", label: "Unit", kind: "text" };
const DECIMALS: Field = { key: "decimals", label: "Decimal places", kind: "number", min: 0, max: 4, integer: true };
const LABEL: Field = { key: "label", label: "Label", kind: "text" };
const BOUNDS: readonly Field[] = [
  { key: "min", label: "Minimum", kind: "number" },
  { key: "max", label: "Maximum", kind: "number" },
];
const METER_FIELDS: readonly Field[] = [
  { key: "path", label: "Reading", kind: "path" }, LABEL, UNIT, DECIMALS, ...BOUNDS,
];

export const GENERIC_WIDGETS: readonly WidgetSpec[] = [
  {
    type: "gauge",
    name: "Gauge",
    category: "Data",
    description: "Draw a numeric reading as a ring.",
    binding: { kind: "any" },
    size: { w: 3, h: 3 },
    min: { w: 2, h: 2 },
    fields: METER_FIELDS,
    defaults: { min: 0, max: 100, decimals: 2 },
    component: Meter,
  },
  {
    type: "progress",
    name: "Progress",
    category: "Data",
    description: "Draw a numeric reading as a horizontal progress bar.",
    binding: { kind: "any" },
    size: { w: 4, h: 2 },
    min: { w: 2, h: 2 },
    fields: METER_FIELDS,
    defaults: { min: 0, max: 100, decimals: 2 },
    component: Meter,
  },
  {
    type: "data.list",
    name: "Table or list",
    category: "Data",
    description: "Show rows from an app, with optional values and status dots.",
    binding: { kind: "any" },
    size: { w: 5, h: 3 },
    min: { w: 2, h: 2 },
    fields: [
      { key: "view", label: "View", kind: "select", choices: [{ value: "table", label: "Table" }, { value: "list", label: "List" }] },
      { key: "path", label: "Rows path", kind: "array-path", hint: "A list in the app's state, such as stations.0.services." },
      { key: "label_path", label: "Item label path", kind: "text", hint: "A field within each row, such as name. Leave empty for a list of words or numbers." },
      { key: "value_path", label: "Item value path", kind: "text", hint: "Leave empty to hide the value column." },
      { key: "status_path", label: "Item status path", kind: "text", hint: "Leave empty to hide the status column." },
      UNIT, DECIMALS,
      { key: "limit", label: "Rows to show", kind: "number", min: 1, max: MAX_DATA_ROWS, integer: true },
    ],
    defaults: { limit: 8, view: "table", decimals: 2 },
    component: DataList,
  },
  {
    type: "data.chart",
    name: "Chart",
    category: "Data",
    description: "Plot an app's numeric series as a line, area or bars.",
    binding: { kind: "any" },
    size: { w: 5, h: 3 },
    min: { w: 2, h: 2 },
    fields: [
      { key: "view", label: "View", kind: "select", choices: [{ value: "line", label: "Line" }, { value: "area", label: "Area" }, { value: "bar", label: "Bars" }] },
      { key: "path", label: "Series path", kind: "array-path", hint: "A list of readings, ordered from oldest to newest." },
      { key: "value_path", label: "Sample value path", kind: "text", hint: "A field within each sample, such as temperature. Leave empty for a list of numbers." },
      LABEL, UNIT, DECIMALS,
      ...BOUNDS.map((field) => ({ ...field, optional: true, hint: "Leave empty to use the data range." })),
      { key: "limit", label: "Samples to show", kind: "number", min: 1, max: MAX_SERIES_POINTS, integer: true },
    ],
    defaults: { limit: 48, view: "line", decimals: 2 },
    component: DataChart,
  },
];
