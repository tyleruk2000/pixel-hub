import type { PixelEvent } from "../api/types";
import { formatClock } from "../lib/format";

const KIND_LABEL: Record<PixelEvent["kind"], string> = {
  "app.switched": "Switch",
  "app.error": "Fault",
  "display.connected": "Link",
  "display.disconnected": "Unlink",
  "settings.changed": "Config",
  auth: "Access",
  "display.panel": "Panel",
  automation: "Event",
  "device.pairing": "Pair",
};

/** A compact event log, newest first, like an annunciator history. */
export function EventList({ events, limit = 12 }: { readonly events: readonly PixelEvent[]; readonly limit?: number }) {
  if (events.length === 0) return <p className="px-4 py-6 text-sm text-ink-faint">No events since PixelHub started.</p>;
  return (
    <ol className="divide-y divide-hairline/70" aria-live="polite" aria-relevant="additions">
      {events.slice(0, limit).map((event) => {
        const colour = event.level === "error" ? "text-red" : event.level === "warning" ? "text-amber" : event.kind === "app.switched" ? "text-amber-dim" : "text-ink-faint";
        return (
          <li key={event.id} className="grid grid-cols-[4rem_3.5rem_minmax(0,1fr)] items-baseline gap-2 px-4 py-2 text-[13px]">
            <time dateTime={event.at} className="font-mono text-[11px] text-ink-faint tabular-nums">
              {formatClock(event.at)}
            </time>
            <span className={`font-mono text-[10px] uppercase tracking-[0.12em] ${colour}`}>{KIND_LABEL[event.kind]}</span>
            <span className={`min-w-0 break-words ${event.level === "error" ? "text-red" : "text-ink-dim"}`}>
              {event.message}
              {event.repeats > 1 && <span className="ml-1.5 font-mono text-[11px] text-ink-faint">×{event.repeats}</span>}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
