/** MQTT, Home Assistant, custom sources and tile previews (`/api/integrations`). */

import type { ApiClient } from "./client";
import type { JsonValue } from "./types";

const enc = encodeURIComponent;

export interface BrokerSettings {
  readonly enabled: boolean;
  readonly host: string;
  readonly port: number;
  readonly username: string;
  readonly allow_anonymous: boolean;
}

export interface MqttSettings {
  readonly enabled: boolean;
  readonly use_bundled_broker: boolean;
  readonly host: string;
  readonly port: number;
  readonly tls: boolean;
  readonly tls_insecure: boolean;
  readonly ca_certificate: string;
  readonly username: string;
  readonly client_id: string;
  readonly keepalive_s: number;
  readonly stale_after_s: number;
  readonly base_topic: string;
  readonly instance: string;
  readonly publish_state: boolean;
  readonly publish_events: boolean;
  readonly accept_commands: boolean;
  readonly ha_discovery: boolean;
  readonly discovery_prefix: string;
  readonly victron_portal_id: string;
  readonly broker: BrokerSettings;
}

export type LinkState = "disabled" | "unavailable" | "connecting" | "connected" | "error";

export interface MqttStatus {
  readonly state: LinkState;
  readonly broker: string | null;
  readonly last_error: string | null;
  readonly connected_since: string | null;
  readonly next_retry_at: string | null;
  readonly failures: number;
  readonly messages_received: number;
  readonly messages_per_s: number;
  readonly dropped: number;
  readonly topics_cached: number;
  readonly subscriptions: number;
}

export interface BrokerStatus {
  readonly installed: boolean;
  readonly running: boolean;
  readonly address: string | null;
  readonly clients: number;
  readonly messages_per_s: number;
  readonly messages_received: number;
  readonly last_error: string | null;
}

export interface MqttOverview {
  readonly settings: MqttSettings;
  readonly status: MqttStatus;
  readonly broker: BrokerStatus;
  readonly client_installed: boolean;
  readonly broker_installed: boolean;
  readonly password_set: boolean;
  readonly broker_password_set: boolean;
}

export interface TestResult {
  readonly ok: boolean;
  readonly message: string;
  readonly elapsed_ms: number | null;
}

export interface InspectedMessage {
  readonly topic: string;
  readonly payload: string;
  readonly size: number;
  readonly retained: boolean;
  readonly received_at: string;
}

export interface Inspector {
  readonly pattern: string | null;
  readonly messages: readonly InspectedMessage[];
}

export interface HomeAssistantSettings {
  readonly enabled: boolean;
  readonly url: string;
  readonly allow_private: boolean;
  readonly verify_tls: boolean;
}

export interface HomeAssistantOverview {
  readonly settings: HomeAssistantSettings;
  readonly status: {
    readonly state: "disabled" | "connecting" | "connected" | "polling" | "error";
    readonly url: string | null;
    readonly version: string | null;
    readonly last_error: string | null;
    readonly connected_since: string | null;
    readonly watched: number;
  };
  readonly token_set: boolean;
}

export interface Entity {
  readonly entity_id: string;
  readonly name: string;
  readonly state: string;
  readonly unit: string | null;
}

export interface Header {
  readonly name: string;
  readonly value: string;
  readonly secret: string | null;
  readonly prefix: string;
}

interface SourceBase {
  readonly id: string;
  readonly name: string;
}

export interface HttpSource extends SourceBase {
  readonly kind: "http";
  readonly url: string;
  readonly allow_private: boolean;
  readonly headers: readonly Header[];
  readonly interval_s: number;
}

export interface RssSource extends SourceBase {
  readonly kind: "rss";
  readonly url: string;
  readonly allow_private: boolean;
  readonly interval_s: number;
  readonly max_items: number;
}

export interface WebhookSource extends SourceBase {
  readonly kind: "webhook";
  readonly token_hash: string;
  readonly stale_after_s: number;
  readonly remember_last: boolean;
  readonly raise_event: boolean;
  readonly event_title: string;
}

export interface PushSource extends SourceBase {
  readonly kind: "push";
  readonly token_hash: string;
  readonly stale_after_s: number;
  /** The token may raise notifications (POST /api/notify). */
  readonly allow_notify: boolean;
  /** The token may change what the display shows (POST /api/goto/<app>). */
  readonly allow_control: boolean;
}

export interface FileSource extends SourceBase {
  readonly kind: "file";
  readonly path: string;
  readonly format: "json" | "text";
  readonly interval_s: number;
}

export type CustomSource = HttpSource | RssSource | WebhookSource | PushSource | FileSource;
export type SourceKind = CustomSource["kind"];

export interface SourcesOverview {
  readonly sources: { readonly sources: readonly CustomSource[] };
  readonly states: readonly {
    readonly id: string;
    readonly kind: SourceKind;
    readonly webhook_path: string | null;
    readonly last_delivery: string | null;
  }[];
  readonly new_tokens: Readonly<Record<string, string>>;
}

export type SourceRef =
  | { readonly kind: "mqtt"; readonly topic: string }
  | { readonly kind: "homeassistant"; readonly entity_id: string }
  | { readonly kind: "custom"; readonly source: string };

export interface Preview {
  readonly ok: boolean;
  readonly text: string | null;
  readonly value: JsonValue;
  readonly raw: string | null;
  readonly received_at: string | null;
  readonly error: string | null;
  readonly kind: "number" | "text" | "boolean" | "list" | "object" | "missing";
}

export type TileKind = "value" | "sparkline" | "gauge" | "ring" | "indicator" | "text" | "pushed";

export interface Thresholds {
  readonly warn: number | null;
  readonly alert: number | null;
  readonly direction: "above" | "below";
  readonly emit_event: boolean;
}

export interface Tile {
  readonly label: string;
  readonly source: SourceRef;
  readonly expression: string;
  readonly kind: TileKind;
  readonly unit: string;
  readonly decimals: number | null;
  readonly min: number;
  readonly max: number;
  readonly on_values: readonly string[];
  readonly on_text: string;
  readonly off_text: string;
  readonly on_color: string;
  readonly off_color: string;
  readonly thresholds: Thresholds;
  readonly history_minutes: number;
}

export interface TilePage {
  readonly title: string;
  readonly tiles: readonly Tile[];
}

export interface TilesConfig {
  readonly pages: readonly TilePage[];
  readonly page_seconds: number;
}

export interface Preset {
  readonly id: string;
  readonly name: string;
  readonly description: string;
  readonly page: TilePage;
}

export function integrationEndpoints(client: ApiClient) {
  return {
    mqtt: () => client.get<MqttOverview>("/api/integrations/mqtt"),
    putMqtt: (settings: MqttSettings) => client.request<MqttOverview>("PUT", "/api/integrations/mqtt", settings),
    testMqtt: (settings: MqttSettings, password: string | null) =>
      client.request<TestResult>("POST", "/api/integrations/mqtt/test", { settings, password }, { strip: ["body", "settings"] }),
    brokerPassword: (password: string | null) =>
      client.request<{ username: string; password: string }>("POST", "/api/integrations/mqtt/broker/password", { password }),
    inspector: () => client.get<Inspector>("/api/integrations/mqtt/inspector"),
    startInspector: (pattern: string) => client.request<Inspector>("PUT", "/api/integrations/mqtt/inspector", { pattern }),
    stopInspector: () => client.request<undefined>("DELETE", "/api/integrations/mqtt/inspector"),

    homeAssistant: () => client.get<HomeAssistantOverview>("/api/integrations/homeassistant"),
    putHomeAssistant: (settings: HomeAssistantSettings) =>
      client.request<HomeAssistantOverview>("PUT", "/api/integrations/homeassistant", settings),
    testHomeAssistant: (settings: HomeAssistantSettings, token: string | null) =>
      client.request<TestResult>("POST", "/api/integrations/homeassistant/test", { settings, token }, { strip: ["body", "settings"] }),
    entities: (query: string) => client.get<Entity[]>(`/api/integrations/homeassistant/entities?q=${enc(query)}`),

    sources: () => client.get<SourcesOverview>("/api/integrations/sources"),
    putSources: (sources: readonly CustomSource[]) =>
      client.request<SourcesOverview>("PUT", "/api/integrations/sources", { sources }, { strip: ["body", "sources"] }),
    newToken: (id: string) =>
      client.request<{ token: string; webhook_path: string }>("POST", `/api/integrations/sources/${enc(id)}/token`, {}),

    presets: () => client.get<Preset[]>("/api/integrations/presets"),
    preview: (source: SourceRef, expression: string) =>
      client.request<Preview>("POST", "/api/integrations/preview", { source, expression }),
  };
}
