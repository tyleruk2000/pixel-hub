/** Response and request shapes of the PixelHub API (docs/api.md). */

export type JsonValue = string | number | boolean | null | JsonValue[] | { [key: string]: JsonValue };
export type JsonObject = { [key: string]: JsonValue };

export interface SessionInfo {
  readonly setup_required: boolean;
  readonly authenticated: boolean;
}

export type HealthState = "ok" | "degraded" | "failed";

export interface HealthStatus {
  readonly status: HealthState;
  readonly message: string | null;
}

export interface Manifest {
  readonly id: string;
  readonly name: string;
  readonly description: string;
  readonly icon: string;
  readonly version: string;
  readonly author: string;
  readonly min_width: number;
  readonly min_height: number;
}

export interface AppInfo {
  readonly id: string;
  readonly manifest: Manifest;
  readonly source: "builtin" | "local";
  readonly config_schema: JsonObject;
  readonly config: JsonObject;
  readonly enabled: boolean;
  readonly health: HealthStatus;
  readonly running: boolean;
  readonly active: boolean;
  readonly renderable: boolean;
}

export interface LogLine {
  readonly at: string;
  readonly level: string;
  readonly message: string;
}

export type Rotation = 0 | 90 | 180 | 270;

export interface DisplaySettings {
  readonly width: number;
  readonly height: number;
  readonly brightness: number;
  readonly rotation: Rotation;
}

export interface Location {
  readonly name: string;
  readonly latitude: number | null;
  readonly longitude: number | null;
}

export interface GeneralSettings {
  readonly location: Location;
  readonly timezone: string | null;
  readonly units: "metric" | "imperial";
  readonly hour_format: 12 | 24;
}

export interface PlaylistItem {
  readonly app: string;
  readonly duration_s: number | null;
}

export interface RotationSettings {
  readonly enabled: boolean;
  readonly default_dwell_s: number;
  readonly items: readonly PlaylistItem[];
}

export type SchedulerMode = "manual" | "rotation" | "override" | "idle" | "setup";

export interface SchedulerStatus {
  readonly active: string;
  readonly mode: SchedulerMode;
  readonly since: string;
  readonly next_change_at: string | null;
  readonly override: { readonly app: string; readonly until: string; readonly reason: string } | null;
  readonly playlist_index: number | null;
}

export interface Automation {
  readonly rotation: RotationSettings;
  readonly status: SchedulerStatus;
}

export interface DisplayClient {
  readonly id: number;
  readonly kind: "main" | "preview" | "monitor";
  readonly app: string | null;
  readonly address: string;
  readonly user_agent: string;
  readonly connected_at: string;
}

export interface NetworkInterface {
  readonly name: string;
  readonly up: boolean;
  readonly addresses: readonly string[];
}

export interface SystemInfo {
  readonly version: string;
  readonly hostname: string;
  readonly platform: string;
  readonly python: string;
  readonly started_at: string;
  readonly uptime_s: number;
  readonly host_uptime_s: number;
  readonly cpu_percent: number;
  readonly cpu_count: number;
  readonly load_average: readonly [number, number, number] | null;
  readonly memory: { readonly process_rss: number; readonly total: number; readonly available: number };
  readonly disk: { readonly path: string; readonly total: number; readonly free: number };
  readonly network: readonly NetworkInterface[];
}

export interface PluginProblem {
  readonly source: string;
  readonly message: string;
}

export interface Health {
  readonly status: "ok" | "degraded";
  readonly version: string;
  readonly apps?: Readonly<Record<string, HealthStatus>>;
  readonly problems?: readonly PluginProblem[];
}

export type EventKind =
  | "app.switched"
  | "app.error"
  | "display.connected"
  | "display.disconnected"
  | "settings.changed"
  | "auth";

export interface PixelEvent {
  readonly id: number;
  readonly at: string;
  readonly kind: EventKind;
  readonly level: "info" | "warning" | "error";
  readonly message: string;
  readonly app: string | null;
  readonly repeats: number;
}

export interface Secret {
  readonly name: string;
  readonly is_set: true;
  readonly updated_at: string;
}

export interface RestoreResult {
  readonly restored_apps: readonly string[];
  readonly skipped_apps: readonly string[];
}

export interface PublicDisplay {
  readonly width: number;
  readonly height: number;
  readonly rotation: Rotation;
  readonly brightness: number;
  readonly logical_width: number;
  readonly logical_height: number;
  readonly active_app: string;
  readonly protocol: number;
}
