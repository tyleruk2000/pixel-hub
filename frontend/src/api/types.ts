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

export type AppCategory = "utilities" | "weather" | "aviation" | "radio-space" | "transport" | "sport" | "diagnostics" | "other";

export interface Manifest {
  readonly id: string;
  readonly name: string;
  readonly description: string;
  readonly icon: string;
  /** Optional 7×7 pictogram: rows of "#" (lit) and "." (dark). */
  readonly icon_art?: readonly string[] | null;
  readonly category?: AppCategory;
  readonly version: string;
  readonly author: string;
  readonly min_width: number;
  readonly min_height: number;
  readonly required_providers?: readonly string[];
  readonly attribution?: string;
  readonly attribution_url?: string | null;
}

export type ProviderState = "idle" | "pending" | "ok" | "stale" | "error";

/** One cached provider key (`ProviderStatus` in docs/providers.md). */
export interface ProviderStatus {
  readonly key: string;
  readonly provider_id: string;
  readonly state: ProviderState;
  /** "simulated" or the live source label. */
  readonly source: string;
  readonly subscribers: number;
  readonly stale: boolean;
  readonly last_success: string | null;
  readonly last_attempt: string | null;
  readonly last_error: string | null;
  readonly consecutive_failures: number;
  readonly next_attempt: string | null;
}

export type ProviderMode = "default" | "live" | "simulated";

export interface ProviderInfo {
  readonly id: string;
  readonly mode: ProviderMode;
  readonly simulated: boolean;
  readonly apps: readonly string[];
  readonly entries: readonly ProviderStatus[];
}

export interface ProvidersOverview {
  readonly simulate: boolean;
  readonly providers: readonly ProviderInfo[];
}

export interface DataSettings {
  readonly simulate: boolean;
  readonly providers: Readonly<Record<string, "live" | "simulated">>;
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
  /** Data providers the app used in its current or last run. */
  readonly providers?: readonly ProviderStatus[];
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

export type HardwareMapping = "adafruit-hat" | "adafruit-hat-pwm" | "regular";
export type PanelType = "" | "FM6126A" | "FM6127";
export type RgbSequence = "RGB" | "RBG" | "GRB" | "GBR" | "BRG" | "BGR";

export interface ColourCorrection {
  readonly red: number;
  readonly green: number;
  readonly blue: number;
  readonly gamma: number;
}

/** HUB75 driver settings (`PUT /api/display/panel`); names follow rpi-rgb-led-matrix. */
export interface PanelSettings {
  readonly enabled: boolean;
  readonly hardware_mapping: HardwareMapping;
  readonly rows: number;
  readonly cols: number;
  readonly chain_length: number;
  readonly parallel: number;
  readonly gpio_slowdown: number;
  readonly panel_type: PanelType;
  readonly row_address_type: number;
  readonly multiplexing: number;
  readonly pwm_bits: number;
  readonly pwm_lsb_nanoseconds: number;
  readonly led_rgb_sequence: RgbSequence;
  readonly disable_hardware_pulsing: boolean;
  readonly colour: ColourCorrection;
}

export type DriverState = "not_installed" | "disabled" | "running" | "error";

export interface PanelStatus {
  readonly state: DriverState;
  readonly message: string | null;
  readonly library_version: string | null;
  readonly running_as: string;
  readonly restart_required: boolean;
  readonly restart_reasons: readonly string[];
  readonly active: PanelSettings | null;
  readonly frames_shown: number;
  readonly frames_dropped: number;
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

export interface Playlist {
  readonly id: string;
  readonly name: string;
  readonly default_dwell_s: number;
  readonly items: readonly PlaylistItem[];
}

export type Weekday = "mon" | "tue" | "wed" | "thu" | "fri" | "sat" | "sun";

export type Target = { readonly kind: "playlist"; readonly playlist: string } | { readonly kind: "app"; readonly app: string };

export interface ScheduleRule {
  readonly id: string;
  readonly name: string;
  readonly enabled: boolean;
  /** Days a period starts on; an end at or before the start runs into the next day. */
  readonly days: readonly Weekday[];
  /** "HH:MM", local time in the configured zone. */
  readonly start: string;
  readonly end: string;
  readonly target: Target;
}

/** `app: null` shows the app that sent the event. */
export type TriggerAction = { readonly kind: "app"; readonly app: string | null } | { readonly kind: "alert" };

export interface EventTrigger {
  readonly id: string;
  readonly name: string;
  readonly enabled: boolean;
  readonly source: string | null;
  readonly kind: string | null;
  readonly min_priority: number;
  readonly action: TriggerAction;
  readonly hold_s: number;
  readonly max_hold_s: number;
  readonly cooldown_s: number;
  readonly debounce_s: number;
  readonly suppress_at_night: boolean;
}

export interface NightMode {
  readonly enabled: boolean;
  readonly start: string;
  readonly end: string;
  readonly brightness: number | null;
  readonly app: string | null;
}

export type SunAnchor = "time" | "sunrise" | "sunset";

export interface BrightnessPoint {
  readonly at: SunAnchor;
  readonly time: string;
  readonly offset_min: number;
  readonly brightness: number;
}

export interface BrightnessSchedule {
  readonly enabled: boolean;
  readonly points: readonly BrightnessPoint[];
}

export interface AutomationSettings {
  readonly playlists: readonly Playlist[];
  readonly default: Target;
  readonly rules: readonly ScheduleRule[];
  readonly triggers: readonly EventTrigger[];
  readonly night: NightMode;
  readonly brightness: BrightnessSchedule;
}

export type SchedulerMode = "event" | "override" | "pin" | "night" | "schedule" | "default" | "idle" | "setup";

export type PriorityName = "low" | "normal" | "high" | "critical";

export interface Interruption {
  readonly source: string;
  readonly kind: string;
  readonly title: string;
  readonly detail: string | null;
  readonly priority: number;
  readonly priority_name: PriorityName;
  readonly trigger: string;
  readonly trigger_name: string;
  /** What the display shows for it; "alert" is the takeover screen. */
  readonly app: string;
  readonly arrived: string;
  readonly until: string;
}

export interface SchedulerStatus {
  readonly active: string;
  readonly mode: SchedulerMode;
  readonly reason: { readonly label: string; readonly until: string | null; readonly returns_to: string | null };
  readonly since: string;
  readonly next_change_at: string | null;
  readonly next_app: string | null;
  readonly override: { readonly app: string; readonly until: string; readonly reason: string } | null;
  readonly interruption: Interruption | null;
  readonly queued: readonly Interruption[];
  readonly playlist: string | null;
  readonly playlist_index: number | null;
  readonly rule: string | null;
  readonly pin: { readonly app: string; readonly until: string | null } | null;
  readonly night: boolean;
  readonly brightness: number;
}

export interface SunToday {
  readonly date: string;
  readonly sunrise: string | null;
  readonly sunset: string | null;
  readonly polar: "day" | "night" | null;
}

export interface Automation {
  readonly settings: AutomationSettings;
  readonly status: SchedulerStatus;
  readonly timezone: string;
  readonly sun: SunToday | null;
}

export interface EventInput {
  readonly source: string;
  readonly kind: string;
  readonly title: string;
  readonly detail: string | null;
  readonly priority: number;
  readonly hold_s: number | null;
}

export type EventOutcome = "shown" | "queued" | "extended" | "debounced" | "cooldown" | "quiet" | "unmatched" | "dropped";

export interface EventResult {
  readonly outcome: EventOutcome;
  readonly trigger: string | null;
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
  /** Data providers whose last fetch failed: "key: message". */
  readonly provider_errors?: readonly string[];
}

export type EventKind =
  | "app.switched"
  | "app.error"
  | "display.connected"
  | "display.disconnected"
  | "settings.changed"
  | "auth"
  | "display.panel"
  | "automation";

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
