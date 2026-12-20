import { useEffect, useState } from "react";
import type { SchedulerStatus } from "../../api/types";
import { useApi } from "../../hooks/useApi";
import { useNow } from "../../hooks/useNow";
import { describeWhy } from "../../lib/automation/status";
import { Lamp } from "../panel";
import { Button } from "../ui";

const TONE = {
  event: { lamp: "red", text: "text-red", edge: "border-l-red" },
  override: { lamp: "amber", text: "text-amber", edge: "border-l-amber" },
  held: { lamp: "amber", text: "text-amber", edge: "border-l-amber-dim" },
  auto: { lamp: "green", text: "text-green", edge: "border-l-green-dim" },
} as const;

/**
 * What the main display shows and why, with a live countdown and the one action
 * that undoes the reason (end an interruption, resume the schedule).
 */
export function WhyStrip({
  status,
  name,
  onChanged,
  compact = false,
}: {
  readonly status: SchedulerStatus;
  readonly name: (app: string) => string;
  /** Called after an action; reload the status. */
  readonly onChanged: () => void;
  readonly compact?: boolean;
}) {
  const { api } = useApi();
  const now = useNow(1000);
  const [busy, setBusy] = useState(false);
  const why = describeWhy(status, name, now);
  const tone = TONE[why.tone];
  const due = status.next_change_at ? new Date(status.next_change_at).getTime() : null;

  // The server switches on its own; fetch the new state shortly after a due change.
  useEffect(() => {
    // A dated rule can be months away, beyond the browser timer range.
    // Regular status polling still covers those distant boundaries.
    if (due === null || due - Date.now() > 2_147_480_000) return;
    const id = window.setTimeout(onChanged, Math.max(0, due - Date.now()) + 600);
    return () => {
      window.clearTimeout(id);
    };
  }, [due, onChanged]);

  const act = (call: () => Promise<unknown>) => {
    setBusy(true);
    call()
      .catch(() => undefined)
      .finally(() => {
        setBusy(false);
        onChanged();
      });
  };

  const action = status.pending ? (
    <span className="flex items-center gap-2">
      <Button size="sm" busy={busy} onClick={() => { act(() => api.pendingEvent("stay")); }}>
        Stay
      </Button>
      <Button size="sm" variant="primary" busy={busy} onClick={() => { act(() => api.pendingEvent("go")); }}>
        Go now
      </Button>
    </span>
  ) :
    status.mode === "event" ? (
      <Button size="sm" variant="danger" busy={busy} onClick={() => { act(api.dismissEvent); }}>
        End interruption
      </Button>
    ) : status.mode === "pin" ? (
      <Button size="sm" busy={busy} onClick={() => { act(api.resumeSchedule); }}>
        Resume schedule
      </Button>
    ) : null;

  return (
    <div
      role="status"
      aria-label="What the display shows and why"
      className={`flex flex-wrap items-center gap-x-4 gap-y-2 border border-hairline border-l-2 bg-panel-950 ${tone.edge} ${compact ? "px-3 py-2" : "px-4 py-3"}`}
    >
      <div className="flex min-w-[min(100%,15rem)] flex-1 items-center gap-3">
        <Lamp on colour={tone.lamp} />
        <div className="min-w-0">
          <p className={`truncate ${compact ? "text-sm" : "text-base"} text-ink`}>
            <span className="font-medium">{name(status.active)}</span>
            <span className="text-ink-faint"> · </span>
            <span className={tone.text}>{why.reason}</span>
          </p>
          {(why.next ?? status.interruption?.detail) && (
            <p className="truncate font-mono text-[11px] uppercase tracking-[0.12em] text-ink-faint tabular-nums">
              {why.next}
              {status.mode === "event" && status.interruption?.detail ? ` · ${status.interruption.detail}` : ""}
            </p>
          )}
        </div>
      </div>
      <div className="ml-auto flex items-center gap-3">
        <span className="font-mono text-[10.5px] uppercase tracking-[0.14em] text-ink-faint tabular-nums" title="Brightness the display runs at now">
          {status.night && <span className="mr-2 text-violet">● Night</span>}
          Brightness <span className="text-ink-dim">{status.brightness}%</span>
        </span>
        {action}
      </div>
    </div>
  );
}
