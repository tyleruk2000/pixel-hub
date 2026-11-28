/**
 * A self-healing, read-only subscription to `/ws/display`.
 *
 * Framework-free so it can be unit-tested with a fake socket and clock. The
 * owner forwards page lifecycle signals (`visibilitychange`, `online`) to
 * {@link DisplayConnection.wake}.
 */

import { backoffDelay } from "./backoff";
import { frameByteLength, parseHello, type Hello } from "./protocol";

/** The subset of `WebSocket` this module relies on. */
export interface SocketLike {
  binaryType: BinaryType;
  onopen: ((event: Event) => void) | null;
  onmessage: ((event: MessageEvent) => void) | null;
  onclose: ((event: CloseEvent) => void) | null;
  onerror: ((event: Event) => void) | null;
  close(): void;
}

export type ConnectionState =
  | { readonly kind: "connecting" }
  | { readonly kind: "open" }
  | { readonly kind: "waiting"; readonly retryAt: number };

export interface ConnectionListener {
  hello(hello: Hello): void;
  /** A frame whose length matches `hello`, the current one. Ownership passes to the listener. */
  frame(rgb: Uint8Array, hello: Hello): void;
  /** Total binary messages discarded so far (wrong length, or before any hello). */
  dropped(total: number): void;
  state(state: ConnectionState): void;
}

export interface ConnectionDeps {
  readonly createSocket: (url: string) => SocketLike;
  readonly now: () => number;
  readonly setTimer: (callback: () => void, ms: number) => unknown;
  readonly clearTimer: (handle: unknown) => void;
  readonly random: () => number;
}

const browserDeps: ConnectionDeps = {
  createSocket: (url) => new WebSocket(url),
  now: () => Date.now(),
  setTimer: (callback, ms) => window.setTimeout(callback, ms),
  clearTimer: (handle) => {
    window.clearTimeout(handle as number);
  },
  random: Math.random,
};

export class DisplayConnection {
  private socket: SocketLike | null = null;
  private hello: Hello | null = null;
  private attempt = 0;
  private droppedTotal = 0;
  private retryTimer: unknown = null;
  private stopped = true;
  private readonly url: string;
  private readonly listener: ConnectionListener;
  private readonly deps: ConnectionDeps;

  constructor(url: string, listener: ConnectionListener, deps: ConnectionDeps = browserDeps) {
    this.url = url;
    this.listener = listener;
    this.deps = deps;
  }

  start(): void {
    if (!this.stopped) return;
    this.stopped = false;
    this.connect();
  }

  stop(): void {
    this.stopped = true;
    this.cancelRetry();
    const socket = this.socket;
    this.socket = null;
    if (socket) {
      detach(socket);
      socket.close();
    }
  }

  /** Retry immediately if a reconnect is pending (page became visible, network came back). */
  wake(): void {
    if (this.stopped || this.retryTimer === null) return;
    this.cancelRetry();
    this.connect();
  }

  private connect(): void {
    this.hello = null;
    this.listener.state({ kind: "connecting" });
    const socket = this.deps.createSocket(this.url);
    socket.binaryType = "arraybuffer";
    socket.onopen = () => {
      this.listener.state({ kind: "open" });
    };
    socket.onmessage = (event) => {
      this.handleMessage(event.data);
    };
    // An error event is always followed by close, so close is the one recovery path.
    socket.onclose = () => {
      this.handleClose(socket);
    };
    this.socket = socket;
  }

  private handleMessage(data: unknown): void {
    if (typeof data === "string") {
      const hello = parseHello(data);
      if (hello) {
        this.hello = hello;
        this.attempt = 0;
        this.listener.hello(hello);
      }
      return;
    }
    if (!(data instanceof ArrayBuffer)) return;
    if (this.hello === null || data.byteLength !== frameByteLength(this.hello)) {
      this.droppedTotal += 1;
      this.listener.dropped(this.droppedTotal);
      return;
    }
    this.listener.frame(new Uint8Array(data), this.hello);
  }

  private handleClose(socket: SocketLike): void {
    if (socket !== this.socket) return;
    detach(socket);
    this.socket = null;
    if (this.stopped) return;
    const delay = backoffDelay(this.attempt, this.deps.random);
    this.attempt += 1;
    this.listener.state({ kind: "waiting", retryAt: this.deps.now() + delay });
    this.retryTimer = this.deps.setTimer(() => {
      this.retryTimer = null;
      this.connect();
    }, delay);
  }

  private cancelRetry(): void {
    if (this.retryTimer !== null) this.deps.clearTimer(this.retryTimer);
    this.retryTimer = null;
  }
}

function detach(socket: SocketLike): void {
  socket.onopen = null;
  socket.onmessage = null;
  socket.onclose = null;
  socket.onerror = null;
}
