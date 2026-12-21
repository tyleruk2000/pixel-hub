import { beforeEach, describe, expect, it } from "vitest";
import { DisplayConnection, type ConnectionDeps, type ConnectionState, type SocketLike } from "./connection";
import type { Hello } from "./protocol";

class FakeSocket implements SocketLike {
  binaryType: BinaryType = "blob";
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  closed = false;
  readonly url: string;

  constructor(url: string) {
    this.url = url;
  }

  close(): void {
    this.closed = true;
  }

  open(): void {
    this.onopen?.(new Event("open"));
  }

  receive(data: string | ArrayBuffer): void {
    this.onmessage?.({ data } as MessageEvent);
  }

  drop(): void {
    this.onclose?.({} as CloseEvent);
  }
}

const HELLO = JSON.stringify({ type: "hello", protocol: 1, width: 2, height: 2, app: "clock", brightness: 80 });

function harness() {
  const sockets: FakeSocket[] = [];
  const timers: { callback: () => void; ms: number; handle: number }[] = [];
  let clock = 1_000;
  const events = {
    hellos: [] as Hello[],
    frames: [] as Uint8Array[],
    dropped: [] as number[],
    states: [] as ConnectionState[],
  };
  const deps: ConnectionDeps = {
    createSocket: (url) => {
      const socket = new FakeSocket(url);
      sockets.push(socket);
      return socket;
    },
    now: () => clock,
    setTimer: (callback, ms) => {
      const handle = timers.length + 1;
      timers.push({ callback, ms, handle });
      return handle;
    },
    clearTimer: (handle) => {
      const index = timers.findIndex((t) => t.handle === handle);
      if (index >= 0) timers.splice(index, 1);
    },
    random: () => 1,
  };
  const connection = new DisplayConnection(
    "ws://test/ws/display",
    {
      hello: (h) => events.hellos.push(h),
      frame: (f) => events.frames.push(f),
      dropped: (n) => events.dropped.push(n),
      state: (s) => events.states.push(s),
    },
    deps,
  );
  const last = () => {
    const socket = sockets.at(-1);
    if (!socket) throw new Error("no socket");
    return socket;
  };
  const fireTimer = () => {
    const timer = timers.shift();
    if (!timer) throw new Error("no timer pending");
    clock += timer.ms;
    timer.callback();
    return timer.ms;
  };
  return { connection, sockets, timers, events, last, fireTimer };
}

describe("DisplayConnection", () => {
  let h: ReturnType<typeof harness>;
  beforeEach(() => {
    h = harness();
    h.connection.start();
  });

  it("opens one socket in arraybuffer mode and reports state", () => {
    expect(h.sockets).toHaveLength(1);
    expect(h.last().binaryType).toBe("arraybuffer");
    h.last().open();
    expect(h.events.states.map((s) => s.kind)).toEqual(["connecting", "open"]);
  });

  it("delivers frames that match the hello geometry", () => {
    h.last().open();
    h.last().receive(HELLO);
    h.last().receive(new Uint8Array(12).fill(9).buffer);
    expect(h.events.hellos[0]).toMatchObject({ width: 2, height: 2, brightness: 80 });
    expect(h.events.frames).toHaveLength(1);
    expect([...(h.events.frames[0] ?? [])]).toEqual(Array(12).fill(9));
  });

  it("counts and discards mismatched frames and frames before any hello", () => {
    h.last().receive(new ArrayBuffer(12));
    h.last().receive(HELLO);
    h.last().receive(new ArrayBuffer(11));
    h.last().receive(new ArrayBuffer(13));
    h.last().receive(new ArrayBuffer(12));
    expect(h.events.dropped).toEqual([1, 2, 3]);
    expect(h.events.frames).toHaveLength(1);
  });

  it("follows a new hello that changes geometry", () => {
    h.last().receive(HELLO);
    h.last().receive(JSON.stringify({ type: "hello", protocol: 1, width: 3, height: 1, app: "x", brightness: 100 }));
    h.last().receive(new ArrayBuffer(12));
    h.last().receive(new ArrayBuffer(9));
    expect(h.events.dropped).toEqual([1]);
    expect(h.events.frames.map((f) => f.length)).toEqual([9]);
  });

  it("ignores unrelated text messages", () => {
    h.last().receive('{"type":"something-else"}');
    expect(h.events.hellos).toHaveLength(0);
  });

  it("reconnects with growing, capped backoff until a hello arrives", () => {
    const delays: number[] = [];
    for (let i = 0; i < 7; i++) {
      h.last().drop();
      const state = h.events.states.at(-1);
      expect(state?.kind).toBe("waiting");
      delays.push(h.fireTimer());
    }
    expect(delays).toEqual([500, 1000, 2000, 4000, 8000, 10_000, 10_000]);
    expect(h.sockets).toHaveLength(8);

    h.last().receive(HELLO);
    h.last().drop();
    expect(h.fireTimer()).toBe(500);
  });

  it("requires a fresh hello on every connection", () => {
    h.last().receive(HELLO);
    h.last().drop();
    h.fireTimer();
    h.last().receive(new ArrayBuffer(12));
    expect(h.events.frames).toHaveLength(0);
    expect(h.events.dropped).toEqual([1]);
  });

  it("reports when the retry is due", () => {
    h.last().drop();
    expect(h.events.states.at(-1)).toEqual({ kind: "waiting", retryAt: 1_500 });
  });

  it("wake() retries immediately when a reconnect is pending, and is a no-op otherwise", () => {
    h.connection.wake();
    expect(h.sockets).toHaveLength(1);
    h.last().drop();
    expect(h.timers).toHaveLength(1);
    h.connection.wake();
    expect(h.timers).toHaveLength(0);
    expect(h.sockets).toHaveLength(2);
  });

  it("stop() closes the socket and never reconnects", () => {
    const socket = h.last();
    h.connection.stop();
    expect(socket.closed).toBe(true);
    socket.drop();
    expect(h.timers).toHaveLength(0);
    h.connection.wake();
    expect(h.sockets).toHaveLength(1);
  });

  it("ignores events from a socket it has replaced", () => {
    const first = h.last();
    first.drop();
    h.fireTimer();
    first.receive(HELLO);
    expect(h.events.hellos).toHaveLength(0);
  });
});
