/** One typed function per API endpoint. */

import type { CityScene } from "../lib/city";
import type { BrowserScreen } from "../dashboard/model";
import { ApiClient } from "./client";
import type { PreviewRequest, WeekPreview } from "./schedule";
import { integrationEndpoints } from "./integrations";
import { simBridgeEndpoints } from "./simbridge";
import type {
  ActionResult,
  AppInfo,
  Assignment,
  BackupContents,
  HttpsStatus,
  NetworkInfo,
  NetworkSettings,
  TlsSettings,
  Automation,
  AutomationSettings,
  DataSettings,
  DeviceCommand,
  Discovery,
  DisplayProfile,
  DisplayClient,
  DisplaySettings,
  EventInput,
  EventResult,
  GeneralSettings,
  Health,
  JsonObject,
  LogLine,
  OperatorEvent,
  PanelSettings,
  PanelStatus,
  PendingDevice,
  PixelEvent,
  ProvidersOverview,
  PublicDisplay,
  RestoreResult,
  SchedulerStatus,
  Secret,
  SessionInfo,
  SystemInfo,
  DisplayTarget,
  TargetDiagnostics,
  TargetUpdate,
  TargetActions,
  TargetAppConfig,
} from "./types";

export interface Panorama {
  readonly panels: readonly { readonly id: string; readonly expected_assignment: Assignment }[];
  readonly scene: CityScene;
  readonly clock: boolean;
  readonly weather: boolean;
  readonly aircraft: boolean;
}

const enc = encodeURIComponent;

export function endpoints(client: ApiClient) {
  return {
    session: () => client.get<SessionInfo>("/api/session"),
    openSession: () => client.request<SessionInfo>("POST", "/api/session", {}),
    completeSetup: () => client.request<SessionInfo>("POST", "/api/setup", {}),

    health: () => client.get<Health>("/api/health"),
    apps: () => client.get<AppInfo[]>("/api/apps"),
    app: (id: string) => client.get<AppInfo>(`/api/apps/${enc(id)}`),
    putAppConfig: (id: string, config: JsonObject) =>
      client.request<AppInfo>("PUT", `/api/apps/${enc(id)}/config`, { config }, { strip: ["body", "config"] }),
    setAppEnabled: (id: string, enabled: boolean) =>
      client.request<AppInfo>("PUT", `/api/apps/${enc(id)}/enabled`, { enabled }),
    runAction: (id: string, action: string) =>
      client.request<ActionResult>("POST", `/api/apps/${enc(id)}/actions/${enc(action)}`, {}),
    appLogs: (id: string) => client.get<LogLine[]>(`/api/apps/${enc(id)}/logs`),

    display: () => client.get<PublicDisplay>("/api/display"),
    displaySettings: () => client.get<DisplaySettings>("/api/display/settings"),
    putDisplaySettings: (settings: DisplaySettings) =>
      client.request<DisplaySettings>("PUT", "/api/display/settings", settings),
    selectApp: (app: string) => client.request<SchedulerStatus>("POST", "/api/display/active", { app }),
    resumeSchedule: () => client.request<SchedulerStatus>("DELETE", "/api/display/active"),
    displayClients: () => client.get<DisplayClient[]>("/api/display/clients"),
    panel: () => client.get<PanelSettings>("/api/display/panel"),
    putPanel: (settings: PanelSettings) => client.request<PanelSettings>("PUT", "/api/display/panel", settings),
    panelStatus: () => client.get<PanelStatus>("/api/display/panel/status"),
    restart: () => client.request<{ restarting: true }>("POST", "/api/system/restart", {}),

    previewSchedule: (request: PreviewRequest) => client.request<WeekPreview>("POST", "/api/automation/preview", request),
    automation: () => client.get<Automation>("/api/automation"),
    putAutomation: (settings: AutomationSettings) => client.request<Automation>("PUT", "/api/automation", settings),
    sendEvent: (event: EventInput) => client.request<EventResult>("POST", "/api/events", event),
    dismissEvent: () => client.request<undefined>("DELETE", "/api/events/active"),
    pendingEvent: (choice: "stay" | "go") => client.request<SchedulerStatus>("POST", `/api/events/pending/${choice}`, {}),

    startTestPattern: (durationSeconds: number) =>
      client.request<SchedulerStatus>("POST", "/api/diagnostics/test-pattern", { duration_s: durationSeconds }),
    stopTestPattern: () => client.request<undefined>("DELETE", "/api/diagnostics/test-pattern"),

    system: () => client.get<SystemInfo>("/api/system"),
    events: () => client.get<PixelEvent[]>("/api/events"),

    providers: () => client.get<ProvidersOverview>("/api/providers"),
    dataSettings: () => client.get<DataSettings>("/api/settings/data"),
    putDataSettings: (settings: DataSettings) => client.request<DataSettings>("PUT", "/api/settings/data", settings),

    general: () => client.get<GeneralSettings>("/api/settings/general"),
    putGeneral: (settings: GeneralSettings) => client.request<GeneralSettings>("PUT", "/api/settings/general", settings),
    secrets: () => client.get<Secret[]>("/api/settings/secrets"),
    putSecret: (name: string, value: string) =>
      client.request<undefined>("PUT", `/api/settings/secrets/${enc(name)}`, { value }),
    deleteSecret: (name: string) => client.request<undefined>("DELETE", `/api/settings/secrets/${enc(name)}`),
    backupContents: () => client.get<BackupContents>("/api/settings/backup/contents"),
    network: () => client.get<NetworkInfo>("/api/settings/network"),
    putNetwork: (settings: NetworkSettings) => client.request<NetworkInfo>("PUT", "/api/settings/network", settings),
    https: () => client.get<HttpsStatus>("/api/settings/https"),
    putHttps: (settings: TlsSettings) => client.request<HttpsStatus>("PUT", "/api/settings/https", settings),
    importCertificate: (certificate: string, privateKey: string) =>
      client.request<{ status: HttpsStatus; warnings: string[] }>("POST", "/api/settings/https/import", { certificate, private_key: privateKey }),
    deleteImportedCertificate: () => client.request<undefined>("DELETE", "/api/settings/https/import"),
    regenerateCertificate: (newCa: boolean) => client.request<HttpsStatus>("POST", "/api/settings/https/regenerate", { new_ca: newCa }),
    restore: (backup: unknown) => client.request<RestoreResult>("POST", "/api/settings/restore", backup),

    browserScreens: () => client.get<BrowserScreen[]>("/api/dashboards/screens"),
    targetActions: (id: string, app: string) => client.get<TargetActions>(`/api/targets/${enc(id)}/apps/${enc(app)}/actions`),
    runTargetAction: (id: string, app: string, action: string, revision: string, inherited: boolean) =>
      client.request<TargetActions>("POST", `/api/targets/${enc(id)}/apps/${enc(app)}/actions/${enc(action)}`, { revision, inherited }),
    applyPanorama: (body: Panorama) => client.request<DisplayTarget[]>("POST", "/api/targets/panorama", body),
    targets: () => client.get<DisplayTarget[]>("/api/targets"),
    targetAppConfig: (id: string, app: string) => client.get<TargetAppConfig>(`/api/targets/${enc(id)}/apps/${enc(app)}/config`),
    putTargetAppConfig: (id: string, app: string, config: JsonObject) =>
      client.request<TargetAppConfig>("PUT", `/api/targets/${enc(id)}/apps/${enc(app)}/config`, { config }, { strip: ["body", "config"] }),
    resetTargetAppConfig: (id: string, app: string) =>
      client.request<TargetAppConfig>("DELETE", `/api/targets/${enc(id)}/apps/${enc(app)}/config`, {}),
    target: (id: string) => client.get<DisplayTarget>(`/api/targets/${enc(id)}`),
    profiles: () => client.get<DisplayProfile[]>("/api/targets/profiles"),
    putTarget: (id: string, update: TargetUpdate) => client.request<DisplayTarget>("PUT", `/api/targets/${enc(id)}`, update),
    deleteTarget: (id: string) => client.request<undefined>("DELETE", `/api/targets/${enc(id)}`),
    addVirtual: (profile: string, name: string | null) =>
      client.request<DisplayTarget>("POST", "/api/targets/virtual", { profile, name }),
    revokeTarget: (id: string) => client.request<DisplayTarget>("POST", `/api/targets/${enc(id)}/revoke`, {}),
    targetCommand: (id: string, command: DeviceCommand, params: { value?: number; duration_s?: number; pattern?: "flash" | "test_pattern" } = {}) =>
      client.request<JsonObject>("POST", `/api/targets/${enc(id)}/commands`, { command, ...params }),
    targetTestPattern: (id: string, durationSeconds: number) =>
      client.request<DisplayTarget>("POST", `/api/targets/${enc(id)}/test-pattern`, { duration_s: durationSeconds }),
    targetInput: (id: string, events: readonly OperatorEvent[]) =>
      client.request<{ results: string[] }>("POST", `/api/targets/${enc(id)}/input`, { events }),
    targetDiagnostics: (id: string) => client.get<TargetDiagnostics>(`/api/targets/${enc(id)}/diagnostics`),
    pendingDevices: () => client.get<PendingDevice[]>("/api/devices/pending"),
    approveDevice: (code: string, name: string, group: string, replace: string | null) =>
      client.request<DisplayTarget>("POST", "/api/devices/approve", { code, name, group, replace }),
    discovery: () => client.get<Discovery>("/api/settings/discovery"),
    putDiscovery: (mdns: boolean) => client.request<Discovery>("PUT", "/api/settings/discovery", { mdns }),
    rejectDevice: (pairingId: string) => client.request<undefined>("DELETE", `/api/devices/pending/${enc(pairingId)}`),
    ...integrationEndpoints(client),
    ...simBridgeEndpoints(client),
  };
}

export type Api = ReturnType<typeof endpoints>;

/** The backup is a download: the browser fetches it with the session cookie. */
export const BACKUP_URL = "/api/settings/backup";
/** The local CA certificate to trust (a download, with the session cookie). */
export const CA_CERT_URL = "/api/settings/https/ca.crt";
