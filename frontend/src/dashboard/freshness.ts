/** How a widget's data should be labelled: never show stale data as live. */

import { age } from "./adapters";
import type { LinkState, SourceState } from "./stream";

export type DataMark = "live" | "sim" | "stale" | "lost" | "error" | "waiting" | "none";

export interface Freshness {
  readonly mark: DataMark;
  /** Chips for the title strip, e.g. `STALE 14M`, `SIM`. */
  readonly chips: readonly { readonly tone: "stale" | "sim" | "bad"; readonly text: string }[];
}

export function freshness(
  source: SourceState | undefined,
  link: LinkState,
  nowMs: number,
  lastSeen: number | null,
  bound: boolean,
): Freshness {
  if (!bound) return { mark: "none", chips: [] };
  const chips: { tone: "stale" | "sim" | "bad"; text: string }[] = [];
  if (link !== "live") {
    const since = lastSeen === null ? null : (nowMs - lastSeen) / 1000;
    chips.push({ tone: "stale", text: since === null ? "OFFLINE" : `OFFLINE ${age(since).toUpperCase()}` });
    return { mark: "lost", chips };
  }
  if (!source) return { mark: "waiting", chips };
  const meta = source.meta;
  if (meta.health === "failed") chips.push({ tone: "bad", text: "FAULT" });
  if (meta.simulated) chips.push({ tone: "sim", text: "SIM" });
  if (meta.data === "stale") {
    const fetched = meta.fetched_at ? Date.parse(meta.fetched_at) : NaN;
    chips.unshift({ tone: "stale", text: Number.isFinite(fetched) ? `STALE ${age((nowMs - fetched) / 1000).toUpperCase()}` : "STALE" });
    return { mark: "stale", chips };
  }
  if (meta.data === "error" || meta.health === "failed") return { mark: "error", chips };
  if (meta.data === "waiting") return { mark: "waiting", chips };
  return { mark: meta.simulated ? "sim" : "live", chips };
}
