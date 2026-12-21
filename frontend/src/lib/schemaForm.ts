/**
 * Turns an app's config JSON Schema (as Pydantic generates it) into form
 * fields, and form input back into a config object.
 *
 * Supported: string, number/integer with bounds, boolean, enum, colour
 * (`format: "color"`), IANA time zone (`format: "timezone"`), lists of strings
 * (typed comma-separated), sets of enum values (`uniqueItems`; toggles), and
 * nullable variants (`anyOf: [X, {type: "null"}]`). Anything else becomes a
 * JSON text field that must parse. The server validates again either way.
 */

import type { JsonObject, JsonValue } from "../api/types";

export type FieldKind = "string" | "number" | "integer" | "boolean" | "enum" | "color" | "timezone" | "list" | "multi" | "json";

export interface EnumOption {
  /** `JSON.stringify` of the value, so 12 and "12" stay distinct in a <select>. */
  readonly key: string;
  readonly value: JsonValue;
  readonly label: string;
}

export interface FieldSpec {
  /** Enum choices of the source field for which this input is active. */
  readonly sources?: readonly string[];
  readonly name: string;
  readonly label: string;
  readonly description: string | undefined;
  readonly kind: FieldKind;
  /** `null` is allowed: an empty input means "not set / follow the default". */
  readonly nullable: boolean;
  readonly required: boolean;
  readonly defaultValue: JsonValue | undefined;
  readonly minimum: number | undefined;
  readonly maximum: number | undefined;
  readonly exclusiveMinimum: number | undefined;
  readonly exclusiveMaximum: number | undefined;
  readonly minLength: number | undefined;
  readonly maxLength: number | undefined;
  /** Item count bounds for "list" and "multi". */
  readonly minItems: number | undefined;
  readonly maxItems: number | undefined;
  /** Choices of an "enum", or the item choices of a "multi". */
  readonly options: readonly EnumOption[];
}

/** What an input holds: text for everything but checkboxes. */
export type FormValue = string | boolean;
export type FormValues = Readonly<Record<string, FormValue>>;

type Schema = Readonly<Record<string, unknown>>;

function isSchema(value: unknown): value is Schema {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function num(value: unknown): number | undefined {
  return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

function str(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}

/** Follow a local `#/$defs/Name` reference. */
function resolve(schema: Schema, root: Schema): Schema {
  const ref = str(schema.$ref);
  if (!ref?.startsWith("#/$defs/")) return schema;
  const defs = root.$defs;
  const target = isSchema(defs) ? defs[ref.slice("#/$defs/".length)] : undefined;
  return isSchema(target) ? { ...target, ...Object.fromEntries(Object.entries(schema).filter(([k]) => k !== "$ref")) } : schema;
}

/** Split `anyOf: [X, {type: null}]` into X plus a nullable flag. */
function unwrapNullable(schema: Schema, root: Schema): { inner: Schema; nullable: boolean } {
  const anyOf = schema.anyOf;
  if (Array.isArray(anyOf)) {
    const variants = anyOf.filter(isSchema).map((s) => resolve(s, root));
    const nonNull = variants.filter((s) => s.type !== "null");
    if (nonNull.length === 1 && variants.length === 2 && nonNull[0]) {
      const rest = Object.fromEntries(Object.entries(schema).filter(([key]) => key !== "anyOf"));
      return { inner: { ...nonNull[0], ...rest }, nullable: true };
    }
  }
  if (Array.isArray(schema.type) && schema.type.includes("null")) {
    const types = (schema.type as unknown[]).filter((t) => t !== "null");
    if (types.length === 1) return { inner: { ...schema, type: types[0] }, nullable: true };
  }
  return { inner: schema, nullable: false };
}

function itemsOf(schema: Schema, root: Schema): Schema | undefined {
  return isSchema(schema.items) ? resolve(schema.items, root) : undefined;
}

function kindOf(schema: Schema, root: Schema): FieldKind {
  if (Array.isArray(schema.enum)) return "enum";
  if (schema.const !== undefined) return "enum";
  const format = str(schema.format);
  switch (schema.type) {
    case "string":
      if (format === "color") return "color";
      if (format === "timezone") return "timezone";
      return "string";
    case "integer":
      return "integer";
    case "number":
      return "number";
    case "boolean":
      return "boolean";
    case "array": {
      const items = itemsOf(schema, root);
      // A set of choices (order and repeats meaningless) is declared with uniqueItems.
      if (schema.uniqueItems === true && items && Array.isArray(items.enum) && items.enum.every((v) => typeof v === "string"))
        return "multi";
      if (items?.type === "string" && items.format === undefined && !Array.isArray(items.enum)) return "list";
      return "json";
    }
    default:
      return "json";
  }
}

function humanise(name: string): string {
  const words = name.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function optionsOf(schema: Schema): EnumOption[] {
  const values = (Array.isArray(schema.enum) ? schema.enum : schema.const !== undefined ? [schema.const] : []) as JsonValue[];
  return values.map((value) => ({
    key: JSON.stringify(value),
    value,
    label: typeof value === "string" ? value : JSON.stringify(value),
  }));
}

export function describeSchema(root: JsonObject): FieldSpec[] {
  const properties = root.properties;
  if (!isSchema(properties)) return [];
  const required = new Set(Array.isArray(root.required) ? root.required.filter((r) => typeof r === "string") : []);
  return Object.entries(properties).flatMap(([name, raw]) => {
    if (!isSchema(raw)) return [];
    const { inner, nullable } = unwrapNullable(resolve(raw, root), root);
    const kind = kindOf(inner, root);
    const sources = inner["x-sources"];
    const spec: FieldSpec = {
      ...(Array.isArray(sources) && sources.length && sources.every((v) => typeof v === "string")
        ? { sources: sources.map((v: string) => JSON.stringify(v)) } : {}),
      name,
      label: str(raw.title) ?? str(inner.title) ?? humanise(name),
      description: str(raw.description) ?? str(inner.description),
      kind,
      nullable,
      required: required.has(name),
      defaultValue: "default" in raw ? raw.default : undefined,
      minimum: num(inner.minimum),
      maximum: num(inner.maximum),
      exclusiveMinimum: num(inner.exclusiveMinimum),
      exclusiveMaximum: num(inner.exclusiveMaximum),
      minLength: num(inner.minLength),
      maxLength: num(inner.maxLength),
      minItems: num(inner.minItems),
      maxItems: num(inner.maxItems),
      options: kind === "enum" ? optionsOf(inner) : kind === "multi" ? optionsOf(itemsOf(inner, root) ?? {}) : [],
    };
    return [spec];
  });
}

/** The input value showing `value` (the field's current config value). */
export function toFormValue(spec: FieldSpec, value: JsonValue | undefined): FormValue {
  if (spec.kind === "boolean") return value === true;
  if (value === null || value === undefined) return "";
  switch (spec.kind) {
    case "enum":
      return JSON.stringify(value);
    case "list":
    case "multi":
      return Array.isArray(value) ? value.map(String).join(spec.kind === "list" ? ", " : ",") : "";
    case "json":
      return JSON.stringify(value, null, 2);
    default:
      return typeof value === "string" ? value : JSON.stringify(value);
  }
}

export function toFormValues(specs: readonly FieldSpec[], config: JsonObject): Record<string, FormValue> {
  return Object.fromEntries(specs.map((spec) => [spec.name, toFormValue(spec, config[spec.name] ?? spec.defaultValue)]));
}

export type Parsed = { readonly ok: true; readonly value: JsonValue } | { readonly ok: false; readonly error: string };

const ok = (value: JsonValue): Parsed => ({ ok: true, value });
const fail = (error: string): Parsed => ({ ok: false, error });

function checkNumber(spec: FieldSpec, n: number): Parsed {
  if (spec.minimum !== undefined && n < spec.minimum) return fail(`Must be at least ${spec.minimum}.`);
  if (spec.maximum !== undefined && n > spec.maximum) return fail(`Must be at most ${spec.maximum}.`);
  if (spec.exclusiveMinimum !== undefined && n <= spec.exclusiveMinimum) return fail(`Must be more than ${spec.exclusiveMinimum}.`);
  if (spec.exclusiveMaximum !== undefined && n >= spec.exclusiveMaximum) return fail(`Must be less than ${spec.exclusiveMaximum}.`);
  return ok(n);
}

/** Parse and check one input; the server remains the authority. */
export function parseField(spec: FieldSpec, raw: FormValue): Parsed {
  if (spec.kind === "boolean") return ok(raw === true);
  const text = typeof raw === "string" ? raw : "";
  const trimmed = text.trim();
  if (trimmed === "" && spec.kind !== "string" && spec.kind !== "list" && spec.kind !== "multi") {
    if (spec.nullable) return ok(null);
    if (spec.defaultValue !== undefined && !spec.required) return ok(spec.defaultValue);
    return fail("Required.");
  }
  switch (spec.kind) {
    case "integer": {
      if (!/^[-+]?\d+$/.test(trimmed)) return fail("Enter a whole number.");
      return checkNumber(spec, Number(trimmed));
    }
    case "number": {
      const n = Number(trimmed);
      if (!Number.isFinite(n)) return fail("Enter a number.");
      return checkNumber(spec, n);
    }
    case "enum": {
      const option = spec.options.find((o) => o.key === trimmed);
      return option ? ok(option.value) : fail("Choose one of the options.");
    }
    case "list":
    case "multi": {
      const items = trimmed.split(spec.kind === "list" ? /[\s,]+/ : ",").filter((item) => item !== "");
      const values = spec.kind === "multi" ? spec.options.map((o) => o.value).filter((v) => typeof v === "string" && items.includes(v)) : items;
      if (spec.minItems !== undefined && values.length < spec.minItems)
        return fail(spec.minItems === 1 ? "Choose at least one." : `At least ${spec.minItems} items.`);
      if (spec.maxItems !== undefined && values.length > spec.maxItems) return fail(`At most ${spec.maxItems} items.`);
      return ok(values);
    }
    case "json": {
      try {
        return ok(JSON.parse(trimmed) as JsonValue);
      } catch {
        return fail("Not valid JSON.");
      }
    }
    case "string": {
      if (text === "" && spec.nullable) return ok(null);
      if (spec.minLength !== undefined && text.length < spec.minLength)
        return fail(spec.minLength === 1 ? "Required." : `At least ${spec.minLength} characters.`);
      if (spec.maxLength !== undefined && text.length > spec.maxLength) return fail(`At most ${spec.maxLength} characters.`);
      return ok(text);
    }
    case "color":
    case "timezone":
      return ok(trimmed);
  }
}

export interface BuildResult {
  readonly config: JsonObject;
  readonly errors: Readonly<Record<string, string>>;
}

export function activeField(spec: FieldSpec, values: FormValues): boolean {
  return !spec.sources || typeof values.source !== "string" || spec.sources.includes(values.source);
}

/** Collect a config object from form values; `errors` is empty when it can be sent. */
export function buildConfig(specs: readonly FieldSpec[], values: FormValues, loaded: FormValues = values): BuildResult {
  const config: Record<string, JsonValue> = {};
  const errors: Record<string, string> = {};
  for (const spec of specs) {
    const raw = (activeField(spec, values) ? values : loaded)[spec.name];
    if (raw === undefined) continue;
    const parsed = parseField(spec, raw);
    if (parsed.ok) config[spec.name] = parsed.value;
    else errors[spec.name] = parsed.error;
  }
  return { config, errors };
}

/** True when any value differs from what was loaded. */
export function isDirty(initial: FormValues, current: FormValues): boolean {
  return Object.keys(current).some((key) => initial[key] !== current[key]);
}

const HEX = /^#[0-9a-f]{6}$/i;

/** A `#rrggbb` value for a colour picker; palette names fall back to black. */
export function swatchHex(value: FormValue): string {
  return typeof value === "string" && HEX.test(value.trim()) ? value.trim().toLowerCase() : "#000000";
}
