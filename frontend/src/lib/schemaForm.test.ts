import { describe, expect, it } from "vitest";
import type { JsonObject } from "../api/types";
import { activeField, buildConfig, describeSchema, isDirty, parseField, swatchHex, toFormValues } from "./schemaForm";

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

describe("list fields", () => {
  // Abridged from the airport-weather and HF-conditions apps' Pydantic schemas.
  const LISTS: JsonObject = {
    properties: {
      stations: { items: { type: "string" }, maxItems: 3, title: "Stations", type: "array" },
      bands: { items: { enum: ["80-40", "30-20", "17-15"], type: "string" }, minItems: 1, uniqueItems: true, title: "Bands", type: "array" },
      matrix: { items: { type: "array", items: { type: "integer" } }, type: "array", default: [] },
    },
    type: "object",
  };
  const [stations, bands, matrix] = describeSchema(LISTS);

  it("recognises string lists, enum sets and leaves the rest as JSON", () => {
    expect([stations?.kind, bands?.kind, matrix?.kind]).toEqual(["list", "multi", "json"]);
    expect(bands?.options.map((o) => o.value)).toEqual(["80-40", "30-20", "17-15"]);
  });

  it("round-trips comma-separated text and keeps option order", () => {
    if (!stations || !bands) throw new Error("specs missing");
    expect(toFormValues([stations, bands], { stations: ["EGLL", "KJFK"], bands: ["17-15", "80-40"] })).toEqual({
      stations: "EGLL, KJFK",
      bands: "17-15,80-40",
    });
    expect(parseField(stations, " egll,kjfk  EDDF ")).toEqual({ ok: true, value: ["egll", "kjfk", "EDDF"] });
    expect(parseField(stations, "")).toEqual({ ok: true, value: [] });
    expect(parseField(stations, "A,B,C,D")).toEqual({ ok: false, error: "At most 3 items." });
    expect(parseField(bands, "17-15,80-40,nonsense")).toEqual({ ok: true, value: ["80-40", "17-15"] });
    expect(parseField(bands, "")).toEqual({ ok: false, error: "Choose at least one." });
  });
});

describe("provider settings", () => {
  const fields = describeSchema({properties: {
    source: {type: "string", enum: ["Demo", "MassDOT", "Custom"]},
    stop: {type: "string", "x-sources": ["MassDOT", "Custom"]},
    url: {type: "string", "x-sources": ["Custom"]},
  }});
  const saved = toFormValues(fields, {source:"Custom", stop:"70076", url:"https://example.org/trips"});
  it("shows only the inputs relevant to this source", () => {
    const visible = (source: string) => fields.filter((spec) => activeField(spec, {source: JSON.stringify(source)})).map((spec) => spec.name);
    expect(visible("Demo")).toEqual(["source"]);
    expect(visible("MassDOT")).toEqual(["source", "stop"]);
    expect(visible("Custom")).toEqual(["source", "stop", "url"]);
  });
  it("keeps saved options instead of sending drafts for hidden fields", () => {
    const form = {...saved, source: JSON.stringify("MassDOT"), stop:"5848", url:"unfinished"};
    expect(buildConfig(fields, form, saved).config).toEqual({source:"MassDOT",stop:"5848",url:"https://example.org/trips"});
  });
});
