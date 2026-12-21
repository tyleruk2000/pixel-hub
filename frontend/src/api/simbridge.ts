/** Settings → Sim bridge: bridge tokens and their status (`/api/sim-bridge`, docs/sim-bridge.md). */

import type { ApiClient } from "./client";

const enc = encodeURIComponent;

export interface SimSeen {
  readonly sim: string;
  readonly running: boolean;
  readonly version: string | null;
  readonly last_message_at: string | null;
}

export interface Bridge {
  readonly id: string;
  readonly name: string;
  readonly created_at: string;
  readonly connected: boolean;
  readonly transport: string | null;
  readonly address: string | null;
  readonly bridge_version: string | null;
  readonly last_message_at: string | null;
  readonly last_message_age_s: number | null;
  readonly accepted: number;
  readonly dropped: number;
  readonly invalid: number;
  readonly last_error: string | null;
  readonly sims: readonly SimSeen[];
}

export interface SimBridgeOverview {
  readonly protocol: number;
  readonly ingest_path: string;
  readonly max_tokens: number;
  readonly bridges: readonly Bridge[];
}

export interface NewBridgeToken {
  readonly bridge: Bridge;
  readonly token: string;
}

export function simBridgeEndpoints(client: ApiClient) {
  return {
    simBridge: () => client.get<SimBridgeOverview>("/api/sim-bridge"),
    createBridgeToken: (name: string) => client.request<NewBridgeToken>("POST", "/api/sim-bridge/tokens", { name }),
    revokeBridgeToken: (id: string) => client.request<undefined>("DELETE", `/api/sim-bridge/tokens/${enc(id)}`, {}),
  };
}
