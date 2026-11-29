/**
 * `/ws/display` wire protocol, version 1 (docs/architecture.md, "Wire protocol").
 *
 * Text messages carry JSON; binary messages carry one RGB888 row-major frame
 * of exactly `width * height * 3` bytes for the most recent hello.
 */

export const PROTOCOL_VERSION = 1;

export interface Hello {
  readonly type: "hello";
  readonly protocol: number;
  readonly width: number;
  readonly height: number;
  readonly app: string;
  /** Server-side panel brightness, 0–100. */
  readonly brightness: number;
}

const MAX_DIMENSION = 1024;

function isDimension(value: unknown): value is number {
  return Number.isInteger(value) && (value as number) > 0 && (value as number) <= MAX_DIMENSION;
}

/** Parses a text message; returns `null` for anything that is not a usable hello. */
export function parseHello(text: string): Hello | null {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    return null;
  }
  if (typeof data !== "object" || data === null) return null;
  const msg = data as Record<string, unknown>;
  if (msg.type !== "hello" || msg.protocol !== PROTOCOL_VERSION) return null;
  if (!isDimension(msg.width) || !isDimension(msg.height)) return null;
  const brightness =
    typeof msg.brightness === "number" && Number.isFinite(msg.brightness)
      ? Math.min(100, Math.max(0, msg.brightness))
      : 100;
  return {
    type: "hello",
    protocol: msg.protocol,
    width: msg.width,
    height: msg.height,
    app: typeof msg.app === "string" ? msg.app : "",
    brightness,
  };
}

export function frameByteLength(hello: Pick<Hello, "width" | "height">): number {
  return hello.width * hello.height * 3;
}

export interface StreamQuery {
  readonly app?: string | undefined;
  readonly width?: number | undefined;
  readonly height?: number | undefined;
  /** A preview inside the management UI, not a display of its own. */
  readonly monitor?: boolean | undefined;
}

/** Builds the same-origin WebSocket URL for the display stream. */
export function displaySocketUrl(location: Pick<Location, "protocol" | "host">, query: StreamQuery): string {
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  const params = new URLSearchParams();
  if (query.app) params.set("app", query.app);
  if (query.width !== undefined) params.set("w", String(query.width));
  if (query.height !== undefined) params.set("h", String(query.height));
  if (query.monitor) params.set("monitor", "1");
  const search = params.toString();
  return `${scheme}//${location.host}/ws/display${search ? `?${search}` : ""}`;
}
