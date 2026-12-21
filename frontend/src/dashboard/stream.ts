/**
 * The `/ws/dashboard` client: the dashboard definition, app states and display state,
 * with reconnects (jittered backoff), a heartbeat watchdog and calm failure states.
 */

import { backoffDelay } from "../lib/backoff";
import { sourcesOf, SYSTEM_SOURCE, type Dashboard } from "./model";

export interface SourceMeta {
  readonly health: "ok" | "degraded" | "failed";
  readonly message?: string | null;
  readonly running?: boolean;
  readonly data?: "ok" | "stale" | "waiting" | "error" | "none";
  readonly simulated?: boolean;
  readonly fetched_at?: string | null;
  readonly error?: string | null;
  readonly updated_at?: string;
}

export interface SourceState {
  readonly rev: number;
  readonly state: unknown;
  readonly meta: SourceMeta;
}

export interface Takeover {
  readonly title: string;
  readonly detail: string | null;
  readonly source: string;
  readonly app: string;
  readonly priority: number;
  readonly since: string;
  readonly until: string;
}

export interface DisplayInfo {
  readonly night: boolean;
  readonly brightness: number;
  readonly takeover: Takeover | null;
}

export interface Viewer {
  readonly via: "session" | "token" | "public";
  readonly control: boolean;
  readonly signed_in: boolean;
}

export interface Hello {
  readonly start_page?: string | null;
  readonly dashboard: Dashboard | null;
  readonly access: Viewer | null;
  readonly server_time: string;
  readonly timezone: string | null;
  readonly hour_format: 12 | 24;
  readonly units: "metric" | "imperial";
}

export type LinkState = "connecting" | "live" | "lost" | "denied";

export interface StreamSnapshot {
  readonly link: LinkState;
  readonly hello: Hello | null;
  readonly sources: ReadonlyMap<string, SourceState>;
  readonly display: DisplayInfo | null;
  /** Server clock minus this device's clock, milliseconds. */
  readonly offsetMs: number;
  /** When the link was last known good (ms, this device's clock). */
  readonly lastSeen: number | null;
  readonly reason: string | null;
}

export const EMPTY_SNAPSHOT: StreamSnapshot = {
  link: "connecting",
  hello: null,
  sources: new Map(),
  display: null,
  offsetMs: 0,
  lastSeen: null,
  reason: null,
};

type Message =
  | ({ readonly type: "hello" } & Hello)
  | { readonly type: "state"; readonly source: string; readonly rev: number; readonly state: unknown; readonly meta: SourceMeta }
  | ({ readonly type: "display" } & DisplayInfo)
  | { readonly type: "ping"; readonly t: string };

function isMessage(value: unknown): value is Message {
  return typeof value === "object" && value !== null && typeof (value as { type?: unknown }).type === "string";
}

/** Apply one server message to a snapshot. Pure, for tests. */
export function reduce(snapshot: StreamSnapshot, message: Message, nowMs: number): StreamSnapshot {
  const seen = { ...snapshot, link: "live" as const, lastSeen: nowMs, reason: null };
  switch (message.type) {
    case "hello": {
      const { dashboard, access, server_time, timezone, hour_format, units } = message;
      const hello: Hello = { dashboard, start_page: message.start_page ?? null, access, server_time, timezone, hour_format, units };
      const sameGrant = snapshot.hello?.access?.via === access?.via
        && snapshot.hello?.dashboard?.id === dashboard?.id;
      let sources = sameGrant ? snapshot.sources : EMPTY_SNAPSHOT.sources;
      if (dashboard && sources.size > 0) {
        const wanted = new Set(sourcesOf(dashboard));
        if (access?.via === "public") wanted.delete(SYSTEM_SOURCE);
        sources = new Map([...sources].filter(([id]) => wanted.has(id)));
      }
      return { ...seen, hello, sources, offsetMs: Date.parse(hello.server_time) - nowMs };
    }
    case "state": {
      const sources = new Map(snapshot.sources);
      sources.set(message.source, { rev: message.rev, state: message.state, meta: message.meta });
      return { ...seen, sources };
    }
    case "display": {
      const display: DisplayInfo = { night: message.night, brightness: message.brightness, takeover: message.takeover };
      return { ...seen, display };
    }
    case "ping":
      return { ...seen, offsetMs: Date.parse(message.t) - nowMs };
  }
}

export interface StreamTarget {
  /** A dashboard id or `default`; null for the editor's preview. */
  readonly id: string | null;
  readonly token?: string | null;
  /** Preview only: the sources to stream. */
  readonly sources?: readonly string[];
}

export function streamUrl(location: Pick<Location, "protocol" | "host">, target: StreamTarget): string {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  const params = new URLSearchParams({ id: target.id ?? "preview" });
  if (target.token) params.set("token", target.token);
  return `${scheme}://${location.host}/ws/dashboard?${params.toString()}`;
}

const WATCHDOG_MS = 45_000;
const DENIED_RETRY_MS = 60_000;

/** One socket with reconnects. Call `close()` to stop for good. */
export class DashboardSocket {
  private socket: WebSocket | null = null;
  private snapshot: StreamSnapshot = EMPTY_SNAPSHOT;
  private attempt = 0;
  private retry: number | null = null;
  private watchdog: number | null = null;
  private closed = false;
  private sources: readonly string[];
  private readonly url: string;
  private readonly onChange: (snapshot: StreamSnapshot) => void;

  constructor(url: string, onChange: (snapshot: StreamSnapshot) => void, sources: readonly string[] = []) {
    this.url = url;
    this.onChange = onChange;
    this.sources = sources;
    this.connect();
  }

  /** Preview connections: change the streamed sources. */
  setSources(sources: readonly string[]): void {
    this.sources = sources;
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify({ type: "sources", sources }));
  }

  /** Reconnect now (the tab became visible, the network came back). */
  wake(): void {
    if (this.closed || this.socket?.readyState === WebSocket.OPEN || this.socket?.readyState === WebSocket.CONNECTING) return;
    this.clearRetry();
    this.connect();
  }

  close(): void {
    this.closed = true;
    this.clearRetry();
    if (this.watchdog !== null) window.clearTimeout(this.watchdog);
    this.socket?.close();
  }

  private emit(next: StreamSnapshot): void {
    this.snapshot = next;
    this.onChange(next);
  }

  private clearRetry(): void {
    if (this.retry !== null) window.clearTimeout(this.retry);
    this.retry = null;
  }

  private armWatchdog(): void {
    if (this.watchdog !== null) window.clearTimeout(this.watchdog);
    this.watchdog = window.setTimeout(() => {
      this.socket?.close();
    }, WATCHDOG_MS);
  }

  private connect(): void {
    if (this.closed) return;
    const socket = new WebSocket(this.url);
    this.socket = socket;
    socket.onopen = () => {
      if (this.closed || this.socket !== socket) return;
      this.attempt = 0;
      this.armWatchdog();
      if (this.sources.length > 0) socket.send(JSON.stringify({ type: "sources", sources: this.sources }));
    };
    socket.onmessage = (event: MessageEvent<unknown>) => {
      if (this.closed || this.socket !== socket || typeof event.data !== "string") return;
      let parsed: unknown;
      try {
        parsed = JSON.parse(event.data);
      } catch {
        return;
      }
      if (!isMessage(parsed)) return;
      this.armWatchdog();
      this.emit(reduce(this.snapshot, parsed, Date.now()));
    };
    socket.onclose = (event) => {
      if (this.socket !== socket) return;
      this.socket = null;
      if (this.closed) return;
      const denied = event.code === 1008;
      this.emit({
        ...(denied ? EMPTY_SNAPSHOT : this.snapshot),
        link: denied ? "denied" : this.snapshot.lastSeen === null ? "connecting" : "lost",
        reason: denied ? event.reason || "No access" : null,
      });
      const delay = denied ? DENIED_RETRY_MS : backoffDelay(this.attempt++);
      this.retry = window.setTimeout(() => {
        this.retry = null;
        this.connect();
      }, delay);
    };
  }
}
