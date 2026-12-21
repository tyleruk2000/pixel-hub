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
  /** The app's controls and whether each is offered now. */
  readonly actions?: readonly AppActionInfo[];
}

/** One app action (`manifest.actions`), e.g. Timers' Start. */
export interface AppActionInfo {
  readonly id: string;
  readonly label: string;
  readonly icon: string | null;
  readonly input: string | null;
  readonly available: boolean;
}

export interface ActionResult {
  readonly app: string;
  readonly action: string;
  readonly running: boolean;
  readonly state: JsonObject;
  readonly actions: readonly AppActionInfo[];
}

export interface LogLine {
  readonly at: string;
  readonly level: string;
  readonly message: string;
}

export type Rotation = 0 | 90 | 180 | 270;

export type PanelTheme = "instrument" | "amber" | "blueprint" | "midnight" | "mint";

export interface DisplaySettings {
  readonly theme?: PanelTheme;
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

export type SunCondition = "day" | "night" | null;

export interface ScheduleRule {
  readonly start_date?: string | null;
  readonly end_date?: string | null;
  readonly sun?: SunCondition;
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
  readonly sun?: SunCondition;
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
  /** Only on these days (local time). */
  readonly days: readonly Weekday[];
  /** Only between these local times (both or neither). */
  readonly active_from: string | null;
  readonly active_until: string | null;
  /** Seconds to announce it on the current screen first (0: at once). */
  readonly announce_s: number;
  /** Only while it lasts: until the source clears it (at most max_hold_s). */
  readonly until_clear: boolean;
  /** An event of this kind from the same source ends it. */
  readonly ends_kind: string | null;
}

export interface TakeoverSettings {
  /** Minimum time between two takeovers. */
  readonly min_gap_s: number;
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
  readonly presets?: readonly ScheduleRule[];
  readonly playlists: readonly Playlist[];
  readonly default: Target;
  readonly rules: readonly ScheduleRule[];
  readonly triggers: readonly EventTrigger[];
  readonly takeovers: TakeoverSettings;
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
  /** While announced: when the display switches to it. */
  readonly starts_at?: string | null;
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
  /** A takeover announced on the current screen (Stay / Go now). */
  readonly pending?: Interruption | null;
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

export type EventOutcome =
  | "shown"
  | "announced"
  | "queued"
  | "extended"
  | "cleared"
  | "stayed"
  | "debounced"
  | "cooldown"
  | "quiet"
  | "unmatched"
  | "dropped";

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
  | "automation"
  | "device.pairing";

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
  /** Version 4 sections restored (`mqtt`, `network`…). */
  readonly restored_sections?: readonly string[];
  /** Sections an older backup does not have: left as they were. */
  readonly unchanged_sections?: readonly string[];
  /** What to do next (credentials to set again, webhooks needing a token…). */
  readonly notes?: readonly string[];
}

export interface BackupContents {
  readonly version: number;
  readonly included: readonly string[];
  readonly excluded: readonly string[];
}

export interface NetworkSettings {
  readonly public_url: string;
  readonly flasher_url: string;
}

export type AddressSource = "setting" | "bind" | "detected" | "local" | "container";

export interface NetworkInfo {
  readonly local_flasher: boolean;
  readonly settings: NetworkSettings;
  readonly address: { readonly url: string | null; readonly source: AddressSource; readonly container: boolean };
  /** What restarts PixelHub after a restart request; null: restart it yourself. */
  readonly restart: "systemd" | "container" | null;
}

export interface TlsSettings {
  readonly enabled: boolean;
  readonly port: number;
  readonly mode: "generated" | "imported";
}

export interface CertInfo {
  readonly subject: string;
  readonly issuer: string;
  readonly dns_names: readonly string[];
  readonly ip_addresses: readonly string[];
  readonly not_before: string;
  readonly not_after: string;
  readonly fingerprint_sha256: string;
}

export type HttpsState = "off" | "not_installed" | "no_certificate" | "serving" | "not_running" | "error";

export interface HttpsStatus {
  readonly settings: TlsSettings;
  readonly installed: boolean;
  readonly state: HttpsState;
  readonly message: string | null;
  readonly certificate: CertInfo | null;
  readonly ca: CertInfo | null;
  readonly imported: CertInfo | null;
  readonly warnings: readonly string[];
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

// -- display targets and devices (docs/api.md, "Displays and devices") ------------------

export type Technology = "led_matrix" | "eink" | "lcd" | "oled" | "amoled" | "browser";
export type RenderProfile = "matrix" | "eink" | "colour";
export type PixelFormat = "RGB888" | "RGB565" | "GRAY8" | "GRAY4" | "GRAY2" | "MONO1";
export type Compression = "none" | "rle" | "deflate";
export type TargetStatus = "online" | "sleeping" | "offline" | "pending" | "revoked";
export type TargetKind = "main" | "device" | "virtual";

export interface DisplayCapabilities {
  readonly id: string;
  readonly model: string;
  readonly firmware_version: string;
  readonly technology: Technology;
  readonly native_width: number;
  readonly native_height: number;
  readonly orientations: readonly Rotation[];
  readonly colour: "rgb" | "gray" | "mono";
  readonly pixel_formats: readonly PixelFormat[];
  readonly max_frame_rate: number;
  readonly min_refresh_interval_s: number;
  readonly touch: { readonly max_points: number; readonly gestures: readonly string[] } | null;
  readonly buttons: readonly string[];
  readonly brightness_control: boolean;
  readonly partial_refresh: boolean;
  readonly battery: boolean;
  readonly deep_sleep: boolean;
  readonly compression: readonly Compression[];
  readonly transport: { readonly modes: readonly ("pull" | "push")[] };
}

export type Assignment =
  | { readonly kind: "weekly"; readonly default: Target; readonly rules: readonly ScheduleRule[] }
  | { readonly kind: "main" }
  | { readonly kind: "app"; readonly app: string }
  | { readonly kind: "playlist"; readonly playlist: string };

export interface TargetSettings {
  readonly theme?: PanelTheme | null;
  readonly orientation: Rotation;
  /** Null follows the main display (its schedule and night mode). */
  readonly brightness: number | null;
  readonly refresh_interval_s: number;
  readonly max_frame_rate: number | null;
  readonly pixel_format: PixelFormat | "auto";
  readonly compression: Compression | "auto";
  readonly transport: "auto" | "pull" | "push";
  readonly dither: boolean;
  readonly accept_input: boolean;
  readonly input_bindings?: Readonly<Record<string, InputBinding>>;
}

export interface TargetActions {
  readonly inherited: boolean;
  readonly revision: string;
  readonly actions: readonly AppActionInfo[];
}

export interface TargetAppConfig {
  readonly config: JsonObject;
  readonly inherited: boolean;
}

export interface DisplayTarget {
  readonly next_switch?: string | null;
  readonly next_app?: string | null;
  readonly schedule_rule?: string | null;
  readonly available_apps?: readonly string[] | null;
  readonly configured_apps: readonly string[];
  readonly id: string;
  readonly name: string;
  readonly group: string;
  readonly kind: TargetKind;
  readonly profile: string | null;
  readonly model: string;
  readonly technology: Technology;
  readonly status: TargetStatus;
  readonly app: string | null;
  readonly assignment: Assignment | { readonly kind: "schedule" };
  readonly settings: TargetSettings;
  readonly effective: {
    readonly pixel_format: PixelFormat;
    readonly compression: Compression;
    readonly mode: "pull" | "push" | "stream";
    readonly brightness: number | null;
    readonly max_frame_rate: number;
    readonly render_profile: RenderProfile;
    readonly logical_width: number;
    readonly logical_height: number;
  };
  readonly telemetry: {
    readonly last_seen: string | null;
    readonly address: string | null;
    readonly rssi_dbm: number | null;
    readonly battery_pct: number | null;
    readonly battery_mv: number | null;
    readonly charging: boolean | null;
    readonly firmware_version: string | null;
    readonly uptime_s: number | null;
    readonly free_heap_bytes: number | null;
    readonly last_frame_at: string | null;
    readonly frame_id: number | null;
    readonly frames_sent: number;
    readonly next_check_in: string | null;
    readonly paired_at: string | null;
    readonly collected_from: string | null;
  };
  readonly capabilities: DisplayCapabilities;
  readonly recommended: readonly string[];
}

export interface TargetUpdate {
  readonly name?: string;
  readonly group?: string;
  readonly settings?: TargetSettings;
  readonly assignment?: Assignment;
  readonly expected_assignment?: Assignment;
}

export interface DisplayProfile {
  readonly id: string;
  readonly label: string;
  readonly description: string;
  readonly technology: Technology;
  readonly native_width: number;
  readonly native_height: number;
  readonly orientation: Rotation;
  readonly colour: string;
  readonly render_profile: RenderProfile;
}

export interface PendingDevice {
  readonly pairing_id: string;
  /** As reported by the device: not verified. */
  readonly model: string;
  readonly reported_id: string;
  readonly technology: Technology;
  readonly native_width: number;
  readonly native_height: number;
  readonly firmware_version: string;
  readonly address: string;
  readonly created_at: string;
  readonly expires_at: string;
}

/** A device's `POST status` report (docs/display-protocol.md §5.5). */
export interface StatusReport {
  readonly firmware_version: string;
  readonly uptime_s: number;
  readonly wake_reason: string;
  readonly free_heap_bytes: number | null;
  readonly rssi_dbm: number | null;
  readonly battery_pct: number | null;
  readonly frame_id_shown: number | null;
}

export interface TargetDiagnostics {
  readonly statuses: readonly { readonly at: string; readonly report: StatusReport }[];
  readonly log: readonly string[];
  readonly pending_commands: readonly JsonObject[];
}

export type DeviceCommand = "set_brightness" | "restart" | "identify" | "refetch_config";

export type InputBinding = "next" | "previous" | "select" | "back" | "home" | "refresh" | "ignore";

export interface OperatorEvent {
  readonly kind: "tap" | "long_press" | "swipe" | "action" | "button";
  readonly button?: string;
  readonly x?: number;
  readonly y?: number;
  readonly direction?: "left" | "right" | "up" | "down";
  readonly name?: Exclude<InputBinding, "ignore">;
}

export interface Discovery {
  readonly mdns: boolean;
  readonly status: {
    readonly state: "off" | "not_installed" | "advertising" | "error";
    readonly message: string | null;
    readonly service: string | null;
  };
}
