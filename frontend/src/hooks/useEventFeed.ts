import { useEffect, useState } from "react";
import type { PixelEvent } from "../api/types";
import { backoffDelay } from "../lib/backoff";
import { parseEventMessage, reduceEvents } from "../lib/events";

export interface EventFeed {
  readonly events: readonly PixelEvent[];
  readonly live: boolean;
}

/** `/ws/events`: a snapshot then live updates, reconnecting with backoff. */
export function useEventFeed(): EventFeed {
  const [events, setEvents] = useState<readonly PixelEvent[]>([]);
  const [live, setLive] = useState(false);

  useEffect(() => {
    let socket: WebSocket | null = null;
    let timer: number | undefined;
    let attempt = 0;
    let stopped = false;
    const url = `${window.location.protocol === "https:" ? "wss:" : "ws:"}//${window.location.host}/ws/events`;

    const connect = () => {
      socket = new WebSocket(url);
      socket.onmessage = (message) => {
        if (typeof message.data !== "string") return;
        const parsed = parseEventMessage(message.data);
        if (!parsed) return;
        attempt = 0;
        setLive(true);
        setEvents((current) => reduceEvents(current, parsed));
      };
      socket.onclose = () => {
        setLive(false);
        if (stopped) return;
        timer = window.setTimeout(connect, backoffDelay(attempt, Math.random));
        attempt += 1;
      };
    };
    connect();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      socket?.close();
    };
  }, []);

  return { events, live };
}
