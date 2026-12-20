/** Management UI primitives: instrument-panel surfaces, controls and readouts. */

import { useRef, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from "react";
import { Lamp } from "./panel";
import { inputClass } from "./styles";


type Variant = "primary" | "default" | "danger" | "ghost";

const variants: Record<Variant, string> = {
  primary: "border-amber bg-amber font-semibold text-panel-950 hover:brightness-110 disabled:bg-panel-800 disabled:text-amber",
  default: "border-hairline bg-panel-800 text-ink-dim hover:border-hairline-strong hover:text-ink",
  danger: "border-red/40 bg-panel-800 text-red hover:border-red",
  ghost: "border-transparent text-ink-dim hover:text-ink",
};

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  readonly variant?: Variant;
  readonly busy?: boolean;
  readonly size?: "md" | "sm";
}

export function Button({ variant = "default", busy = false, size = "md", className = "", children, disabled, ...rest }: ButtonProps) {
  const height = size === "sm" ? "min-h-9 px-2.5 py-1 text-[11px]" : "min-h-10 px-3.5 py-2 text-[11.5px]";
  return (
    <button
      type="button"
      disabled={disabled === true || busy}
      aria-busy={busy || undefined}
      className={`inline-flex max-w-full items-center justify-center gap-2 rounded-xs border font-mono uppercase tracking-[0.09em] transition-colors select-none disabled:cursor-not-allowed disabled:opacity-40 ${height} ${variants[variant]} ${className}`}
      {...rest}
    >
      {busy && <span aria-hidden="true" className="size-1.5 animate-pulse bg-current" />}
      {children}
    </button>
  );
}

/** A machined panel with an engraved title strip. */
export function Panel({
  title,
  aside,
  children,
  className = "",
  bodyClassName = "p-4",
  id,
}: {
  readonly title: string;
  readonly aside?: ReactNode;
  readonly children: ReactNode;
  readonly className?: string;
  readonly bodyClassName?: string;
  readonly id?: string;
}) {
  const headingId = id ? `${id}-title` : undefined;
  return (
    <section id={id} aria-labelledby={headingId} className={`surface flex min-w-0 flex-col rounded-sm ${className}`}>
      <header className="flex min-h-11 flex-wrap items-center justify-between gap-2 rounded-t-sm border-b border-hairline bg-panel-850 px-4 py-2">
        <h2 id={headingId} className="label-engraved font-medium text-ink-dim">
          {title}
        </h2>
        {aside && <div className="flex min-w-0 items-center gap-2">{aside}</div>}
      </header>
      <div className={`min-w-0 flex-1 ${bodyClassName}`}>{children}</div>
    </section>
  );
}

export function PageHeader({ title, kicker, children }: { readonly title: string; readonly kicker: string; readonly children?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3 sm:mb-6">
      <div className="min-w-0">
        <p className="label-engraved text-amber-dim [overflow-wrap:anywhere]">{kicker}</p>
        <h1 className="mt-2 text-[1.65rem] leading-tight font-semibold tracking-tight sm:text-3xl text-ink [overflow-wrap:anywhere]">{title}</h1>
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </div>
  );
}

export function Field({
  label,
  htmlFor,
  hint,
  error,
  children,
  className = "",
}: {
  readonly label: string;
  readonly htmlFor: string;
  readonly hint?: ReactNode;
  readonly error?: string | undefined;
  readonly children: ReactNode;
  readonly className?: string;
}) {
  return (
    <div className={`flex min-w-0 flex-col gap-1.5 ${className}`}>
      <label htmlFor={htmlFor} className="font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">
        {label}
      </label>
      {children}
      {error ? (
        <p id={`${htmlFor}-error`} role="alert" className="text-xs text-red">
          {error}
        </p>
      ) : (
        hint && (
          <p id={`${htmlFor}-hint`} className="text-xs leading-relaxed text-ink-faint">
            {hint}
          </p>
        )
      )}
    </div>
  );
}

export function TextInput({ invalid, ...rest }: InputHTMLAttributes<HTMLInputElement> & { readonly invalid?: boolean }) {
  return <input aria-invalid={invalid || undefined} className={inputClass} {...rest} />;
}

export function Select({ invalid, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement> & { readonly invalid?: boolean }) {
  return (
    <select aria-invalid={invalid || undefined} className={`${inputClass} appearance-none bg-[length:10px] pr-8`} style={{ backgroundImage: CHEVRON, backgroundRepeat: "no-repeat", backgroundPosition: "right 12px center" }} {...rest}>
      {children}
    </select>
  );
}

const CHEVRON = `url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 6'%3E%3Cpath d='M1 1l4 4 4-4' fill='none' stroke='%23959e98' stroke-width='1.4'/%3E%3C/svg%3E")`;

/** An on/off switch styled as a latching panel button. */
export function Toggle({
  checked,
  onChange,
  label,
  disabled = false,
  id,
}: {
  readonly checked: boolean;
  readonly onChange: (next: boolean) => void;
  readonly label: string;
  readonly disabled?: boolean;
  readonly id?: string;
}) {
  return (
    <button
      id={id}
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => {
        onChange(!checked);
      }}
      className={`inline-flex h-8 shrink-0 items-center gap-2 rounded-xs border px-2.5 font-mono text-[10.5px] uppercase tracking-[0.14em] transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
        checked ? "border-green-dim bg-panel-700 text-green" : "border-hairline bg-panel-800 text-ink-faint hover:text-ink-dim"
      }`}
    >
      <Lamp on={checked} colour="green" />
      {checked ? "On" : "Off"}
    </button>
  );
}

type Tone = "error" | "info" | "ok" | "warn";

const toneClass: Record<Tone, string> = {
  error: "border-l-red text-red",
  info: "border-l-hairline-strong text-ink-dim",
  ok: "border-l-green text-green",
  warn: "border-l-amber text-amber",
};

export function Notice({ tone = "info", children, className = "" }: { readonly tone?: Tone; readonly children: ReactNode; readonly className?: string }) {
  return (
    <div role={tone === "error" ? "alert" : "status"} className={`border border-hairline border-l-2 bg-panel-950 px-3 py-2 text-sm ${toneClass[tone]} ${className}`}>
      {children}
    </div>
  );
}

export function Loading({ label = "Reading" }: { readonly label?: string }) {
  return (
    <p role="status" className="flex items-center gap-2 py-6 font-mono text-[11px] uppercase tracking-[0.16em] text-ink-faint">
      <span aria-hidden="true" className="size-1.5 animate-pulse bg-amber" />
      {label}…
    </p>
  );
}

export function Readout({
  label,
  value,
  unit,
  tone = "ink",
}: {
  readonly label: string;
  readonly value: ReactNode;
  readonly unit?: string;
  readonly tone?: "ink" | "amber" | "green" | "red";
}) {
  const colour = { ink: "text-ink", amber: "text-amber", green: "text-green", red: "text-red" }[tone];
  return (
    <div className="flex min-w-0 flex-col gap-1.5 bg-panel-900 px-4 py-3">
      <dt className="label-engraved">{label}</dt>
      <dd className={`truncate font-mono text-lg leading-none tabular-nums ${colour}`}>
        {value}
        {unit && <span className="ml-1 text-xs text-ink-faint">{unit}</span>}
      </dd>
    </div>
  );
}

/** A thin horizontal gauge, 0–100. */
export function Gauge({ percent, label }: { readonly percent: number; readonly label: string }) {
  const clamped = Math.max(0, Math.min(100, percent));
  const colour = clamped > 85 ? "bg-red" : clamped > 60 ? "bg-amber" : "bg-green";
  return (
    <div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(clamped)} className="relative h-1 w-full bg-panel-700">
      <div className={`absolute inset-y-0 left-0 ${colour}`} style={{ width: `${clamped}%` }} />
    </div>
  );
}

const healthLamp = { ok: "green", degraded: "amber", failed: "red" } as const;

export function StatusTag({ status, children }: { readonly status: "ok" | "degraded" | "failed" | "off"; readonly children: ReactNode }) {
  const text = { ok: "text-green", degraded: "text-amber", failed: "text-red", off: "text-ink-faint" }[status];
  return (
    <span className={`inline-flex items-center gap-1.5 font-mono text-[10.5px] uppercase tracking-[0.14em] ${text}`}>
      <Lamp on={status !== "off"} colour={status === "off" ? "amber" : healthLamp[status]} />
      {children}
    </span>
  );
}

/** Copyable monospace value (URLs, addresses). Works on plain-http LAN pages too. */
export function CopyField({ value, label, id }: { readonly value: string; readonly label: string; readonly id?: string }) {
  const input = useRef<HTMLInputElement>(null);
  const [copied, setCopied] = useState(false);
  const copy = () => {
    const done = () => {
      setCopied(true);
      window.setTimeout(() => {
        setCopied(false);
      }, 1500);
    };
    // navigator.clipboard exists only in secure contexts (https or localhost).
    if (window.isSecureContext && "clipboard" in navigator) {
      navigator.clipboard.writeText(value).then(done, () => undefined);
      return;
    }
    input.current?.select();
    // eslint-disable-next-line @typescript-eslint/no-deprecated -- the only option over plain http
    if (document.execCommand("copy")) done();
  };
  return (
    <div className="flex min-w-0 items-stretch gap-1">
      <input
        ref={input}
        id={id}
        readOnly
        value={value}
        aria-label={label}
        className={`${inputClass} text-xs`}
        onFocus={(e) => {
          e.currentTarget.select();
        }}
      />
      <Button onClick={copy} aria-label={`Copy ${label}`} className="w-20">
        {copied ? "Copied" : "Copy"}
      </Button>
    </div>
  );
}
