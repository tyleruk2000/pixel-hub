import { useEffect, useMemo, useState } from "react";
import { DisplayConnection, type ConnectionState } from "../lib/connection";
import { displaySocketUrl, type Hello, type StreamQuery } from "../lib/protocol";

/** A received frame together with the geometry it was sent for. */
export interface Frame {
  readonly rgb: Uint8Array;
  readonly columns: number;
  readonly rows: number;
  readonly receivedAt: number;
}

/** What a viewer should be told about the link. */
export type Link = "live" | "lost" | "connecting";

export interface DisplayStream {
  readonly hello: Hello | null;
  /** The last valid frame; kept (never invented) while the link is down. */
  readonly frame: Frame | null;
  readonly state: ConnectionState;
  /** `live` once the hello arrived; `lost` if a frame was shown before; else `connecting`. */
  readonly link: Link;
  /** Binary messages discarded because they did not match the hello. */
  readonly dropped: number;
}

export function useDisplayStream(query: StreamQuery & { readonly paused?: boolean }): DisplayStream {
  const { app, width, height, monitor, target, profile, orientation, paused = false } = query;
  const url = useMemo(
    () => displaySocketUrl(window.location, { app, width, height, monitor, target, profile, orientation }),
    [app, width, height, monitor, target, profile, orientation],
  );
  const [hello, setHello] = useState<Hello | null>(null);
  const [frame, setFrame] = useState<Frame | null>(null);
  const [state, setState] = useState<ConnectionState>({ kind: "connecting" });
  const [live, setLive] = useState(false);
  const [dropped, setDropped] = useState(0);

  useEffect(() => {
    // A simulated outage (device emulator): no socket; the last frame stays on screen.
    if (paused) return;
    const connection = new DisplayConnection(url, {
      hello: (next) => {
        setHello(next);
        setLive(true);
      },
      frame: (rgb, { width, height }) => {
        setFrame({ rgb, columns: width, rows: height, receivedAt: Date.now() });
      },
      dropped: setDropped,
      state: (next) => {
        if (next.kind !== "open") setLive(false);
        setState(next);
      },
    });
    const wake = () => {
      if (document.visibilityState === "visible") connection.wake();
    };
    document.addEventListener("visibilitychange", wake);
    window.addEventListener("online", wake);
    connection.start();
    return () => {
      document.removeEventListener("visibilitychange", wake);
      window.removeEventListener("online", wake);
      connection.stop();
    };
  }, [url, paused]);

  const link: Link = live && !paused ? "live" : frame ? "lost" : "connecting";
  return { hello, frame, state: paused ? { kind: "connecting" } : state, link, dropped };
}
