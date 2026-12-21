/** Instrument-panel primitives shared by the control bar and pages. */

import type { ButtonHTMLAttributes, ReactNode } from "react";

const buttonBase =
  "inline-flex h-8 min-w-8 items-center justify-center gap-1.5 rounded-xs border px-2.5 font-mono text-[11px] " +
  "uppercase tracking-[0.12em] transition-colors select-none disabled:cursor-not-allowed disabled:opacity-35";

const idle = "border-hairline bg-panel-800 text-ink-dim hover:border-hairline-strong hover:text-ink";
const engaged = "border-amber-dim bg-panel-700 text-amber";

interface PanelButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** For toggles: renders `aria-pressed` and an annunciator lamp. */
  readonly pressed?: boolean;
}

export function PanelButton({ pressed, className = "", children, ...rest }: PanelButtonProps) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      className={`${buttonBase} ${pressed ? engaged : idle} ${className}`}
      {...rest}
    >
      {pressed !== undefined && <Lamp on={pressed} />}
      {children}
    </button>
  );
}

/** A small square indicator lamp. */
export function Lamp({ on, colour = "amber" }: { readonly on: boolean; readonly colour?: "amber" | "green" | "red" }) {
  const lit = { amber: "bg-amber shadow-[0_0_6px_var(--color-amber)]", green: "bg-green shadow-[0_0_6px_var(--color-green)]", red: "bg-red shadow-[0_0_6px_var(--color-red)]" }[colour];
  return <span aria-hidden="true" className={`size-1.5 shrink-0 rounded-xs ${on ? lit : "bg-panel-700 ring-1 ring-hairline-strong"}`} />;
}

/** A labelled cluster of controls, like a section of an instrument panel. */
export function PanelGroup({ label, children }: { readonly label: string; readonly children: ReactNode }) {
  return (
    <div role="group" aria-label={label} className="flex flex-col gap-1.5">
      <span aria-hidden="true" className="label-engraved px-0.5">
        {label}
      </span>
      <div className="flex items-center gap-1">{children}</div>
    </div>
  );
}
