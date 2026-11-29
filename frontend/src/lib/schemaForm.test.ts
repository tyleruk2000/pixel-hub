import { describe, expect, it } from "vitest";
import type { JsonObject } from "../api/types";
import { buildConfig, describeSchema, isDirty, parseField, swatchHex, toFormValues } from "./schemaForm";

/** Abridged from the clock and test pattern apps' real Pydantic schemas. */
const SCHEMA: JsonObject = {
  $defs: { Pattern: { enum: ["bars", "grid"], title: "Pattern", type: "string" } },
  properties: {
    timezone: {
      anyOf: [{ type: "string", format: "timezone" }, { type: "null" }],
      default: null,
      description: "IANA time zone",
      title: "Timezone",
    },
    hour_format: { anyOf: [{ enum: [12, 24], type: "integer" }, { type: "null" }], default: null, title: "Hour Format" },
    show_seconds: { type: "boolean", default: false, title: "Show Seconds" },
    date_format: { type: "string", default: "%a %d %b", minLength: 1, title: "Date Format" },
    color: { type: "string", format: "color", default: "#ffb000", title: "Color" },
    pattern: { $ref: "#/$defs/Pattern", default: "bars" },
    cycle_seconds: { type: "number", default: 5, minimum: 1, maximum: 3600, title: "Cycle Seconds" },
    walk_rate: { type: "number", default: 10, exclusiveMinimum: 0, title: "Walk Rate" },
    count: { type: "integer", default: 3, title: "Count" },
    cycle: { type: "array", items: { $ref: "#/$defs/Pattern" }, default: [], title: "Cycle" },
  },
  title: "Config",
  type: "object",
};

const specs = describeSchema(SCHEMA);
const byName = Object.fromEntries(specs.map((s) => [s.name, s]));

describe("describeSchema", () => {
  it("maps each property to a field kind", () => {
    expect(specs.map((s) => [s.name, s.kind, s.nullable])).toEqual([
      ["timezone", "timezone", true],
      ["hour_format", "enum", true],
      ["show_seconds", "boolean", false],
      ["date_format", "string", false],
      ["color", "color", false],
      ["pattern", "enum", false],
      ["cycle_seconds", "number", false],
      ["walk_rate", "number", false],
      ["count", "integer", false],
      ["cycle", "json", false],
    ]);
    expect(byName.timezone?.description).toBe("IANA time zone");
    expect(byName.pattern?.label).toBe("Pattern");
    expect(byName.hour_format?.options.map((o) => o.key)).toEqual(["12", "24"]);
    expect(byName.cycle_seconds?.maximum).toBe(3600);
  });

  it("tolerates schemas without properties", () => {
    expect(describeSchema({ type: "object" })).toEqual([]);
  });
});

describe("form values", () => {
  const values = toFormValues(specs, { color: "#00ff00", hour_format: 12, cycle: ["bars"] });

  it("shows config values, falling back to defaults", () => {
    expect(values.color).toBe("#00ff00");
    expect(values.hour_format).toBe("12");
    expect(values.timezone).toBe("");
    expect(values.show_seconds).toBe(false);
    expect(values.date_format).toBe("%a %d %b");
    expect(values.pattern).toBe('"bars"');
    expect(values.cycle).toBe('[\n  "bars"\n]');
  });

  it("round-trips into a config", () => {
    const { config, errors } = buildConfig(specs, values);
    expect(errors).toEqual({});
    expect(config).toMatchObject({ timezone: null, hour_format: 12, color: "#00ff00", pattern: "bars", cycle: ["bars"] });
    expect(isDirty(values, values)).toBe(false);
    expect(isDirty(values, { ...values, color: "#000000" })).toBe(true);
  });

  it("reports field errors before sending", () => {
    const { errors } = buildConfig(specs, {
      ...values,
      cycle_seconds: "0.5",
      walk_rate: "0",
      count: "2.5",
      date_format: "",
      cycle: "[oops",
      pattern: '"plaid"',
    });
    expect(errors).toEqual({
      cycle_seconds: "Must be at least 1.",
      walk_rate: "Must be more than 0.",
      count: "Enter a whole number.",
      date_format: "Required.",
      cycle: "Not valid JSON.",
      pattern: "Choose one of the options.",
    });
  });

  it("uses defaults for empty optional numbers", () => {
    const spec = byName.count;
    expect(spec && parseField(spec, "")).toEqual({ ok: true, value: 3 });
  });
});

describe("swatchHex", () => {
  it("accepts hex and falls back for palette names", () => {
    expect(swatchHex("#FFB000")).toBe("#ffb000");
    expect(swatchHex("amber")).toBe("#000000");
  });
});
