/** Small shared pieces for the integration panels. */

import type { ReactNode } from "react";
import type { TestResult } from "../../api/integrations";
import { Notice, StatusTag, Toggle } from "../ui";

export function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

/** A labelled switch row with an explanation underneath. */
export function SwitchRow({
  label,
  hint,
  checked,
  onChange,
  disabled = false,
  id,
}: {
  readonly label: string;
  readonly hint?: ReactNode;
  readonly checked: boolean;
  readonly onChange: (next: boolean) => void;
  readonly disabled?: boolean;
  readonly id?: string;
}) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div className="min-w-0">
        <p className="font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">{label}</p>
        {hint && <p className="mt-1 text-xs leading-relaxed text-ink-faint">{hint}</p>}
      </div>
      <Toggle checked={checked} onChange={onChange} label={label} disabled={disabled} {...(id ? { id } : {})} />
    </div>
  );
}

export function SubHeading({ children }: { readonly children: ReactNode }) {
  return <h3 className="label-engraved border-t border-hairline pt-4 text-ink-dim">{children}</h3>;
}

export function TestOutcome({ result }: { readonly result: TestResult | null }) {
  if (!result) return null;
  const time = result.elapsed_ms !== null && result.ok ? ` (${result.elapsed_ms} ms)` : "";
  return (
    <Notice tone={result.ok ? "ok" : "error"}>
      {result.ok ? "Connection works: " : "Connection failed: "}
      {result.message}
      {time}
    </Notice>
  );
}

const LINK = {
  connected: ["ok", "Connected"],
  polling: ["degraded", "Polling"],
  connecting: ["degraded", "Connecting"],
  error: ["failed", "Error"],
  unavailable: ["failed", "Not installed"],
  disabled: ["off", "Off"],
} as const;

export function LinkTag({ state }: { readonly state: keyof typeof LINK }) {
  const [status, text] = LINK[state];
  return <StatusTag status={status}>{text}</StatusTag>;
}
