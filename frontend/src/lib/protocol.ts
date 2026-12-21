/**
 * `/ws/display` wire protocol, version 1 (docs/architecture.md, "Wire protocol").
 *
 * Text messages carry JSON; binary messages carry one RGB888 row-major frame
 * of exactly `width * height * 3` bytes for the most recent hello.
 */

export const PROTOCOL_VERSION = 1;

/** What kind of display a device preview (`?target=` / `?profile=`) shows. */
export interface DisplayInfo {
  readonly id: string | null;
  readonly name: string;
  readonly kind: "device" | "virtual";
  readonly model: string;
  readonly technology: "led_matrix" | "eink" | "lcd" | "oled" | "amoled" | "browser";
  readonly colour: "rgb" | "gray" | "mono";
  readonly render_profile: "matrix" | "eink" | "colour";
  readonly orientation: 0 | 90 | 180 | 270;
  readonly native_width: number;
  readonly native_height: number;
  readonly pixel_format: string;
  readonly min_refresh_interval_s: number;
  readonly touch: boolean;
}

export interface Hello {
  readonly type: "hello";
  readonly protocol: number;
  readonly width: number;
  readonly height: number;
  readonly app: string;
  /** Server-side panel brightness, 0–100. */
  readonly brightness: number;
  /** Present for device previews only. */
  readonly display?: DisplayInfo;
}

const TECHNOLOGIES = new Set(["led_matrix", "eink", "lcd", "oled", "amoled", "browser"]);
const PROFILES = new Set(["matrix", "eink", "colour"]);

function parseDisplay(value: unknown): DisplayInfo | undefined {
  if (typeof value !== "object" || value === null) return undefined;
  const d = value as Record<string, unknown>;
  const orientation = d.orientation;
  if (
    typeof d.name !== "string" ||
    typeof d.technology !== "string" ||
    !TECHNOLOGIES.has(d.technology) ||
    typeof d.render_profile !== "string" ||
    !PROFILES.has(d.render_profile) ||
    (orientation !== 0 && orientation !== 90 && orientation !== 180 && orientation !== 270) ||
    !isDimension(d.native_width) ||
    !isDimension(d.native_height)
  ) {
    return undefined;
  }
  return {
    id: typeof d.id === "string" ? d.id : null,
    name: d.name,
    kind: d.kind === "device" ? "device" : "virtual",
    model: typeof d.model === "string" ? d.model : "",
    technology: d.technology as DisplayInfo["technology"],
    colour: d.colour === "mono" || d.colour === "gray" ? d.colour : "rgb",
    render_profile: d.render_profile as DisplayInfo["render_profile"],
    orientation,
    native_width: d.native_width,
    native_height: d.native_height,
    pixel_format: typeof d.pixel_format === "string" ? d.pixel_format : "RGB888",
    min_refresh_interval_s: typeof d.min_refresh_interval_s === "number" && d.min_refresh_interval_s >= 0 ? d.min_refresh_interval_s : 0,
    touch: d.touch === true,
  };
}

const MAX_DIMENSION = 4096;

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
  const display = parseDisplay(msg.display);
  return {
    type: "hello",
    protocol: msg.protocol,
    width: msg.width,
    height: msg.height,
    app: typeof msg.app === "string" ? msg.app : "",
    brightness,
    ...(display && { display }),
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
  /** A managed display target (device or virtual), as it shows frames. */
  readonly target?: string | undefined;
  /** A display profile such as `eink-792x272`, previewed without a stored target. */
  readonly profile?: string | undefined;
  /** Mounting for profile previews, clockwise degrees. */
  readonly orientation?: number | undefined;
}

/** Builds the same-origin WebSocket URL for the display stream. */
export function displaySocketUrl(location: Pick<Location, "protocol" | "host">, query: StreamQuery): string {
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  const params = new URLSearchParams();
  if (query.app) params.set("app", query.app);
  if (query.width !== undefined) params.set("w", String(query.width));
  if (query.height !== undefined) params.set("h", String(query.height));
  if (query.monitor) params.set("monitor", "1");
  if (query.target) params.set("target", query.target);
  if (query.profile) params.set("profile", query.profile);
  if (query.orientation !== undefined) params.set("o", String(query.orientation));
  const search = params.toString();
  return `${scheme}//${location.host}/ws/display${search ? `?${search}` : ""}`;
}
