/** The live event list: a snapshot, then upserts by id (repeats update in place). */

import type { PixelEvent } from "../api/types";

export const MAX_EVENTS = 200;

export type EventMessage =
  | { readonly type: "snapshot"; readonly events: readonly PixelEvent[] }
  | { readonly type: "event"; readonly event: PixelEvent };

function isEvent(value: unknown): value is PixelEvent {
  if (typeof value !== "object" || value === null) return false;
  const e = value as Record<string, unknown>;
  return typeof e.id === "number" && typeof e.at === "string" && typeof e.kind === "string" && typeof e.message === "string";
}

/** Parses a `/ws/events` text message; `null` for anything unexpected. */
export function parseEventMessage(text: string): EventMessage | null {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    return null;
  }
  if (typeof data !== "object" || data === null) return null;
  const msg = data as Record<string, unknown>;
  if (msg.type === "snapshot" && Array.isArray(msg.events)) return { type: "snapshot", events: msg.events.filter(isEvent) };
  if (msg.type === "event" && isEvent(msg.event)) return { type: "event", event: msg.event };
  return null;
}

/** Newest first, at most {@link MAX_EVENTS}. */
export function reduceEvents(current: readonly PixelEvent[], message: EventMessage): readonly PixelEvent[] {
  if (message.type === "snapshot") return [...message.events].sort((a, b) => b.id - a.id).slice(0, MAX_EVENTS);
  const rest = current.filter((e) => e.id !== message.event.id);
  return [message.event, ...rest].sort((a, b) => b.id - a.id).slice(0, MAX_EVENTS);
}
