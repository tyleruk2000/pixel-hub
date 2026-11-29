import { useEffect, useRef, useState } from "react";
import { DashboardSocket, EMPTY_SNAPSHOT, streamUrl, type StreamSnapshot, type StreamTarget } from "./stream";

/** Live dashboard data. Preview targets (`id: null`) follow `sources` without reconnecting. */
export function useDashboardStream(target: StreamTarget): StreamSnapshot {
  const [snapshot, setSnapshot] = useState<StreamSnapshot>(EMPTY_SNAPSHOT);
  const socket = useRef<DashboardSocket | null>(null);
  const { id, token } = target;
  const sourcesKey = (target.sources ?? []).join(",");

  useEffect(() => {
    const created = new DashboardSocket(
      streamUrl(window.location, { id, token: token ?? null }),
      setSnapshot,
      sourcesKey ? sourcesKey.split(",") : [],
    );
    socket.current = created;
    const wake = () => {
      if (document.visibilityState === "visible") created.wake();
    };
    document.addEventListener("visibilitychange", wake);
    window.addEventListener("online", wake);
    return () => {
      document.removeEventListener("visibilitychange", wake);
      window.removeEventListener("online", wake);
      created.close();
      socket.current = null;
      setSnapshot(EMPTY_SNAPSHOT);
    };
    // Sources are sent on the open socket below, not by reconnecting.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, token]);

  useEffect(() => {
    socket.current?.setSources(sourcesKey ? sourcesKey.split(",") : []);
  }, [sourcesKey]);

  return snapshot;
}
