/** "What's showing and why", in words, from the scheduler status. */

import type { SchedulerStatus } from "../../api/types";
import { formatAge } from "../format";

export interface Why {
  /** "Schedule: Morning", "Event: Aircraft overhead". */
  readonly reason: string;
  /** "next: Weather in 12 s", "returns to Clock in 20 s", or null. */
  readonly next: string | null;
  readonly tone: "event" | "override" | "held" | "auto";
}

const TONE: Readonly<Record<SchedulerStatus["mode"], Why["tone"]>> = {
  event: "event",
  override: "override",
  pin: "held",
  night: "held",
  schedule: "auto",
  default: "auto",
  idle: "auto",
  setup: "override",
};

export function describeWhy(status: SchedulerStatus, name: (app: string) => string, now: number): Why {
  const at = status.next_change_at ? new Date(status.next_change_at).getTime() : null;
  const left = at === null ? null : formatAge(Math.max(0, at - now));
  let next: string | null = null;
  if (status.mode === "event" || status.mode === "override") {
    const back = status.reason.returns_to;
    const queued = status.queued.length;
    if (status.mode === "event" && queued > 0 && status.next_app) next = `then ${name(status.next_app)}${left ? ` in ${left}` : ""} (${queued} waiting)`;
    else if (back) next = `returns to ${name(back)}${left ? ` in ${left}` : ""}`;
  } else if (status.mode === "pin") {
    next = left ? `schedule resumes in ${left}` : "until you resume the schedule";
  } else if (status.pending) {
    next = `${status.pending.title}: ${name(status.pending.app)}${left ? ` in ${left}` : ""} · stay or go now`;
  } else if (left) {
    next = status.next_app ? `next: ${name(status.next_app)} in ${left}` : `changes in ${left}`;
  }
  return { reason: status.reason.label, next, tone: TONE[status.mode] };
}

/** The display name of an app id, including the built-in alert screen. */
export function appName(apps: ReadonlyMap<string, { readonly manifest: { readonly name: string } }>, id: string): string {
  if (id === "alert") return "Alert screen";
  return apps.get(id)?.manifest.name ?? id;
}
