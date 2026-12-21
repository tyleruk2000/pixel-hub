/** Pure helpers for the integration settings and the tile editor (tested with vitest). */

import type { CustomSource, SourceKind, SourceRef, Thresholds, Tile, TileKind, TilePage, TilesConfig } from "../api/integrations";

export const MAX_PAGES = 6;
export const MAX_TILES = 6;
export const MAX_SOURCES = 32;
const SOURCE_ID = /^[a-z0-9][a-z0-9_-]{0,31}$/;

export const TILE_KINDS: readonly { readonly kind: TileKind; readonly label: string; readonly hint: string }[] = [
  { kind: "value", label: "Big value", hint: "A large number or word with its unit" },
  { kind: "sparkline", label: "Value + history", hint: "The value with a line of the last hour" },
  { kind: "gauge", label: "Gauge", hint: "The value and a bar from min to max" },
  { kind: "ring", label: "Progress ring", hint: "A circular gauge from min to max" },
  { kind: "indicator", label: "On / off", hint: "A lamp and ON/OFF (or your words)" },
  { kind: "text", label: "Text", hint: "Up to a few lines of text" },
  { kind: "pushed", label: "Pushed value", hint: "A push key's value, level colour, progress and expiry" },
];

export const NO_THRESHOLDS: Thresholds = { warn: null, alert: null, direction: "above", emit_event: false };

/** Numeric strings from MQTT and Home Assistant are common. Missing data has no arc. */
export function ringFraction(tile: Tile, value: unknown): number | null {
  if (typeof value !== "number" && !(typeof value === "string" && /^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(value.trim()))) return null;
  const n = Number(value);
  if (!Number.isFinite(n) || tile.max <= tile.min) return null;
  return Math.max(0, Math.min(1, (n - tile.min) / (tile.max - tile.min)));
}

export function newTile(source: SourceRef, label = ""): Tile {
  return {
    label,
    source,
    expression: source.kind === "homeassistant" ? "state" : "",
    kind: "value",
    unit: "",
    decimals: null,
    min: 0,
    max: 100,
    on_values: ["on", "true", "1", "open", "home", "yes", "online"],
    on_text: "ON",
    off_text: "OFF",
    on_color: "#28cd5a",
    off_color: "#4b4b4b",
    thresholds: NO_THRESHOLDS,
    history_minutes: 60,
  };
}

function record(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

function str(value: unknown, fallback: string): string {
  return typeof value === "string" ? value : fallback;
}

function num(value: unknown, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

function nullableNum(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function toSourceRef(value: unknown): SourceRef {
  const raw = record(value);
  if (raw.kind === "homeassistant") return { kind: "homeassistant", entity_id: str(raw.entity_id, "") };
  if (raw.kind === "custom") return { kind: "custom", source: str(raw.source, "") };
  return { kind: "mqtt", topic: str(raw.topic, "") };
}

const KINDS = new Set<string>(TILE_KINDS.map((k) => k.kind));

export function toTile(value: unknown): Tile {
  const raw = record(value);
  const base = newTile(toSourceRef(raw.source), str(raw.label, ""));
  const thresholds = record(raw.thresholds);
  const kind = typeof raw.kind === "string" && KINDS.has(raw.kind) ? (raw.kind as TileKind) : "value";
  return {
    ...base,
    expression: str(raw.expression, base.expression),
    kind,
    unit: str(raw.unit, ""),
    decimals: nullableNum(raw.decimals),
    min: num(raw.min, 0),
    max: num(raw.max, 100),
    on_values: Array.isArray(raw.on_values) ? raw.on_values.filter((v): v is string => typeof v === "string") : base.on_values,
    on_text: str(raw.on_text, base.on_text),
    off_text: str(raw.off_text, base.off_text),
    on_color: str(raw.on_color, base.on_color),
    off_color: str(raw.off_color, base.off_color),
    thresholds: {
      warn: nullableNum(thresholds.warn),
      alert: nullableNum(thresholds.alert),
      direction: thresholds.direction === "below" ? "below" : "above",
      emit_event: thresholds.emit_event === true,
    },
    history_minutes: num(raw.history_minutes, 60),
  };
}

/** The stored config (which may omit defaults) as a complete editor model. */
export function toTilesConfig(value: unknown): TilesConfig {
  const raw = record(value);
  const pages = Array.isArray(raw.pages) ? raw.pages : [];
  return {
    page_seconds: num(raw.page_seconds, 10),
    pages: pages.map((page) => {
      const p = record(page);
      return { title: str(p.title, "Dashboard"), tiles: (Array.isArray(p.tiles) ? p.tiles : []).map(toTile) };
    }),
  };
}

export function move<T>(items: readonly T[], from: number, to: number): T[] {
  const next = [...items];
  if (from < 0 || from >= next.length || to < 0 || to >= next.length) return next;
  const [item] = next.splice(from, 1);
  if (item !== undefined) next.splice(to, 0, item);
  return next;
}

export function replaceAt<T>(items: readonly T[], index: number, item: T): T[] {
  return items.map((current, i) => (i === index ? item : current));
}

export function removeAt<T>(items: readonly T[], index: number): T[] {
  return items.filter((_, i) => i !== index);
}

export function updateTile(config: TilesConfig, page: number, index: number, tile: Tile): TilesConfig {
  const target = config.pages[page];
  if (!target) return config;
  return { ...config, pages: replaceAt(config.pages, page, { ...target, tiles: replaceAt(target.tiles, index, tile) }) };
}

export function addPage(config: TilesConfig, page: TilePage): TilesConfig {
  if (config.pages.length >= MAX_PAGES) return config;
  return { ...config, pages: [...config.pages, page] };
}

/** The end of a long topic, which is the part that tells tiles apart. */
export function shortTopic(topic: string, levels = 3): string {
  const parts = topic.split("/");
  return parts.length > levels && topic.length > 24 ? `…/${parts.slice(-levels).join("/")}` : topic;
}

export function sourceLabel(ref: SourceRef): string {
  if (ref.kind === "mqtt") return shortTopic(ref.topic) || "MQTT topic";
  if (ref.kind === "homeassistant") return ref.entity_id || "Home Assistant entity";
  return ref.source || "Custom source";
}

/** Problems the server would reject, by field, so the editor can mark them before saving. */
export function tileProblems(tile: Tile): Record<string, string> {
  const problems: Record<string, string> = {};
  const source = tile.source;
  if (source.kind === "mqtt") {
    if (!source.topic) problems.source = "Enter a topic.";
    else if (/[+#]/.test(source.topic)) problems.source = "Use an exact topic (no + or #).";
  } else if (source.kind === "homeassistant") {
    if (!/^[a-z0-9_]+\.[a-z0-9_]+$/.test(source.entity_id)) problems.source = "Pick an entity, e.g. sensor.outdoor_temperature.";
  } else if (!SOURCE_ID.test(source.source)) {
    problems.source = "Pick a custom source.";
  }
  if (tile.label.length > 16) problems.label = "At most 16 characters.";
  if (tile.unit.length > 8) problems.unit = "At most 8 characters.";
  if (tile.max <= tile.min) problems.max = "Max must be greater than min.";
  const { warn, alert, direction } = tile.thresholds;
  if (warn !== null && alert !== null && (direction === "above" ? warn > alert : warn < alert)) {
    problems.thresholds = direction === "above" ? "Red must be at or above amber." : "Red must be at or below amber.";
  }
  return problems;
}

export function configProblems(config: TilesConfig): number {
  return config.pages.reduce(
    (count, page) => count + (page.tiles.length === 0 ? 1 : 0) + page.tiles.filter((t) => Object.keys(tileProblems(t)).length > 0).length,
    0,
  );
}

/** A unique, valid source id from a name: "Front door" → "front-door", "front-door-2". */
export function sourceId(name: string, taken: readonly string[]): string {
  const base =
    name
      .toLowerCase()
      .normalize("NFKD")
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 28) || "source";
  const used = new Set(taken);
  if (!used.has(base)) return base;
  for (let n = 2; n < 1000; n += 1) {
    const candidate = `${base}-${n}`;
    if (!used.has(candidate)) return candidate;
  }
  return `${base}-${Date.now() % 10000}`;
}

export function newSource(kind: SourceKind, name: string, taken: readonly string[]): CustomSource {
  const id = sourceId(name, taken);
  if (kind === "http") return { kind, id, name, url: "https://", allow_private: false, headers: [], interval_s: 300 };
  if (kind === "rss") return { kind, id, name, url: "https://", allow_private: false, interval_s: 900, max_items: 10 };
  if (kind === "file") return { kind, id, name, path: `${id}.json`, format: "json", interval_s: 30 };
  if (kind === "push") return { kind, id, name, token_hash: "", stale_after_s: 3600, allow_notify: false, allow_control: false };
  return { kind, id, name, token_hash: "", stale_after_s: 3600, remember_last: false, raise_event: false, event_title: "" };
}

export function webhookUrl(origin: string, path: string, token?: string): string {
  return token ? `${origin}${path}?token=${encodeURIComponent(token)}` : `${origin}${path}`;
}

export function curlExample(origin: string, path: string, token: string): string {
  return `curl -X POST ${origin}${path} -H 'X-PixelHub-Token: ${token}' -H 'Content-Type: application/json' -d '{"value": 21.5}'`;
}

/** A push key's example: a value with a unit, a level and a time to live. */
export function pushExample(origin: string, path: string, token: string): string {
  return `curl -X POST ${origin}${path} -H 'X-PixelHub-Token: ${token}' -H 'Content-Type: application/json' -d '{"value": 21.5, "unit": "°C", "level": "ok", "ttl": 3600}'`;
}

export function isPrivateHost(url: string): boolean {
  let host: string;
  try {
    host = new URL(url).hostname;
  } catch {
    return false;
  }
  return (
    host === "localhost" ||
    host.endsWith(".local") ||
    host.endsWith(".lan") ||
    /^(10\.|127\.|192\.168\.|169\.254\.)/.test(host) ||
    /^172\.(1[6-9]|2\d|3[01])\./.test(host) ||
    !host.includes(".")
  );
}

/** "3 s ago" style ages for the inspector and statuses. */
export function ago(iso: string | null, now: number): string {
  if (!iso) return "never";
  const seconds = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (seconds < 60) return `${seconds} s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  return `${Math.floor(seconds / 86400)} d ago`;
}

export function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}
