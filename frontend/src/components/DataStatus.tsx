/** Data-source status: badges for app cards and a detailed per-provider list. */

import type { ProviderStatus } from "../api/types";
import { useNow } from "../hooks/useNow";
import { relative, summarise, type DataTone } from "../lib/catalogue";
import { Lamp } from "./panel";

const TONE_TEXT: Record<DataTone, string> = {
  ok: "text-green",
  stale: "text-amber",
  error: "text-red",
  waiting: "text-ink-dim",
  idle: "text-ink-faint",
};
const TONE_LAMP: Record<DataTone, "green" | "amber" | "red"> = { ok: "green", stale: "amber", error: "red", waiting: "amber", idle: "amber" };

/** Small uppercase tag marking simulated data, as on the matrix. */
export function SimBadge({ className = "" }: { readonly className?: string }) {
  return (
    <span title="Simulated data: no network requests are made" className={`inline-flex h-4 items-center rounded-xs bg-violet px-1 font-mono text-[9.5px] font-semibold tracking-[0.12em] text-black ${className}`}>
      SIM
    </span>
  );
}

/** One line for an app card: lamp, state and age, plus SIM. */
export function DataLine({ statuses }: { readonly statuses: readonly ProviderStatus[] | undefined }) {
  const now = useNow(30000);
  const summary = summarise(statuses);
  if (!summary) return null;
  return (
    <span className={`inline-flex min-w-0 items-center gap-1.5 font-mono text-[10.5px] uppercase tracking-[0.12em] ${TONE_TEXT[summary.tone]}`} title={summary.error ?? undefined}>
      <Lamp on={summary.tone !== "idle"} colour={TONE_LAMP[summary.tone]} />
      <span className="truncate">
        {summary.label}
        {summary.lastSuccess && <span className="text-ink-faint"> · {relative(summary.lastSuccess, now)}</span>}
      </span>
      {summary.simulated && <SimBadge />}
    </span>
  );
}

const STATE_TONE: Record<ProviderStatus["state"], DataTone> = { ok: "ok", stale: "stale", error: "error", pending: "waiting", idle: "idle" };
const STATE_TEXT: Record<ProviderStatus["state"], string> = { ok: "OK", stale: "Stale", error: "Error", pending: "Waiting", idle: "Idle" };

/** Every provider key with its state, last success, next attempt and last error. */
export function ProviderList({ statuses, empty }: { readonly statuses: readonly ProviderStatus[]; readonly empty: string }) {
  const now = useNow(15000);
  if (statuses.length === 0) return <p className="text-sm text-ink-faint">{empty}</p>;
  return (
    <ul className="flex flex-col divide-y divide-hairline">
      {statuses.map((s) => {
        const tone = STATE_TONE[s.state];
        return (
          <li key={s.key} className="flex flex-col gap-1 py-2 first:pt-0 last:pb-0">
            <div className="flex min-w-0 items-center gap-2">
              <Lamp on={tone !== "idle"} colour={TONE_LAMP[tone]} />
              <span className="min-w-0 flex-1 truncate font-mono text-xs text-ink">{s.key}</span>
              {s.source === "simulated" && <SimBadge />}
              <span className={`font-mono text-[10.5px] uppercase tracking-[0.12em] ${TONE_TEXT[tone]}`}>{STATE_TEXT[s.state]}</span>
            </div>
            <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-0.5 pl-3.5 font-mono text-[11px] text-ink-faint">
              <dt>Last data</dt>
              <dd className="text-ink-dim">{relative(s.last_success, now)}</dd>
              <dt>Next try</dt>
              <dd className="text-ink-dim">{s.next_attempt ? relative(s.next_attempt, now) : "when shown"}</dd>
              <dt>Source</dt>
              <dd className="truncate text-ink-dim">{s.source}</dd>
              {s.last_error && (
                <>
                  <dt>Last error</dt>
                  <dd className="break-words text-red">
                    {s.last_error}
                    {s.consecutive_failures > 1 ? ` (×${s.consecutive_failures})` : ""}
                  </dd>
                </>
              )}
            </dl>
          </li>
        );
      })}
    </ul>
  );
}

/** "Weather data by Open-Meteo.com (CC BY 4.0)", linked where the source asks for a link. */
export function Attribution({
  text,
  url,
  className = "",
}: {
  readonly text?: string | undefined;
  readonly url?: string | null | undefined;
  readonly className?: string;
}) {
  if (!text) return null;
  return (
    <p className={`text-[11px] leading-snug text-ink-faint ${className}`}>
      {url ? (
        <a href={url} target="_blank" rel="noreferrer noopener" className="underline-offset-2 hover:text-ink-dim hover:underline">
          {text}
        </a>
      ) : (
        text
      )}
    </p>
  );
}
