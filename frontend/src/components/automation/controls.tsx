/** Small form controls shared by the automation editors. */

import { useState, type ReactNode } from "react";
import type { AppInfo, Playlist, SunCondition, Target, Weekday } from "../../api/types";
import { DAYS, DAY_SHORT, WEEKDAYS, WEEKEND } from "../../lib/automation/timeline";
import { inputClass } from "../styles";
import { Field, Select } from "../ui";

export function SunField({ id, value, hasLocation, onChange }: {
  readonly id: string;
  readonly value: SunCondition;
  readonly hasLocation: boolean;
  readonly onChange: (value: SunCondition) => void;
}) {
  return (
    <Field label="Sun condition" htmlFor={id} hint={hasLocation ? "Uses local sunrise and sunset within the selected hours." : "Set coordinates under Settings → Location to use daylight or darkness."}>
      <Select id={id} value={value ?? ""} onChange={(event) => {
        const next = event.target.value;
        onChange(next === "day" || next === "night" ? next : null);
      }}>
        <option value="">Any light</option>
        <option value="day" disabled={!hasLocation}>Daylight only</option>
        <option value="night" disabled={!hasLocation}>After dark only</option>
      </Select>
    </Field>
  );
}

export function TimeField({
  id,
  label,
  value,
  error,
  onChange,
}: {
  readonly id: string;
  readonly label: string;
  readonly value: string;
  readonly error?: string | undefined;
  readonly onChange: (value: string) => void;
}) {
  return (
    <Field label={label} htmlFor={id} error={error}>
      <input
        id={id}
        type="time"
        step={60}
        required
        value={value}
        aria-invalid={error ? true : undefined}
        onChange={(e) => {
          if (e.target.value) onChange(e.target.value.slice(0, 5));
        }}
        className={`${inputClass} [color-scheme:dark]`}
      />
    </Field>
  );
}

/** A whole number of seconds (or other unit); invalid text stays local until fixed. */
export function NumberField({
  id,
  label,
  value,
  unit,
  min,
  max,
  error,
  hint,
  onChange,
}: {
  readonly id: string;
  readonly label: string;
  readonly value: number;
  readonly unit: string;
  readonly min: number;
  readonly max: number;
  readonly error?: string | undefined;
  readonly hint?: ReactNode;
  readonly onChange: (value: number) => void;
}) {
  // Text the person is typing; it follows `value` again once that changes.
  const [draft, setDraft] = useState<{ readonly value: number; readonly text: string } | null>(null);
  const text = draft && draft.value === value ? draft.text : String(value);
  const n = Number(text);
  const local = /^-?\d+$/.test(text.trim()) && n >= min && n <= max ? undefined : `${min}–${max} ${unit}.`;
  return (
    <Field label={label} htmlFor={id} error={error ?? (text === String(value) ? undefined : local)} hint={hint}>
      <div className="flex items-center gap-1.5">
        <input
          id={id}
          inputMode="numeric"
          value={text}
          aria-invalid={error || local ? true : undefined}
          onChange={(e) => {
            const next = Number(e.target.value);
            const valid = /^-?\d+$/.test(e.target.value.trim()) && next >= min && next <= max;
            setDraft({ value: valid ? next : value, text: e.target.value });
            if (valid) onChange(next);
          }}
          className={`${inputClass} text-right`}
        />
        <span className="w-6 shrink-0 font-mono text-[10.5px] text-ink-faint">{unit}</span>
      </div>
    </Field>
  );
}

const PRESETS: readonly { label: string; days: readonly Weekday[] }[] = [
  { label: "Weekdays", days: WEEKDAYS },
  { label: "Weekend", days: WEEKEND },
  { label: "Every day", days: DAYS },
];

export function DayPicker({
  value,
  onChange,
  error,
}: {
  readonly value: readonly Weekday[];
  readonly onChange: (days: Weekday[]) => void;
  readonly error?: string | undefined;
}) {
  const set = new Set(value);
  return (
    <fieldset className="flex min-w-0 flex-col gap-1.5">
      <legend className="mb-1.5 font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">Days it starts on</legend>
      <div className="mb-1 flex flex-wrap gap-1.5">
        {PRESETS.map((preset) => {
          const pressed = preset.days.length === set.size && preset.days.every((day) => set.has(day));
          return (
            <button
              key={preset.label}
              type="button"
              aria-pressed={pressed}
              onClick={() => { onChange([...preset.days]); }}
              className={`h-8 rounded-xs border px-2.5 font-mono text-[10.5px] uppercase tracking-[0.08em] transition-colors ${pressed ? "border-amber-dim bg-amber/10 text-amber" : "border-hairline bg-panel-950 text-ink-dim hover:text-ink"}`}
            >
              {preset.label}
            </button>
          );
        })}
      </div>
      <div className="grid grid-cols-7 gap-1">
        {DAYS.map((day) => {
          const on = set.has(day);
          return (
            <button
              key={day}
              type="button"
              aria-pressed={on}
              aria-label={DAY_SHORT[day]}
              onClick={() => {
                const next = DAYS.filter((d) => (d === day ? !on : set.has(d)));
                if (next.length) onChange(next);
              }}
              className={`h-9 rounded-xs border font-mono text-[11px] uppercase transition-colors ${
                on ? "border-amber-dim bg-panel-700 text-amber" : "border-hairline bg-panel-950 text-ink-faint hover:text-ink-dim"
              }`}
            >
              {DAY_SHORT[day].slice(0, 2)}
            </button>
          );
        })}
      </div>
      {error && (
        <p role="alert" className="text-xs text-red">
          {error}
        </p>
      )}
    </fieldset>
  );
}

function encode(target: Target): string {
  return target.kind === "playlist" ? `playlist:${target.playlist}` : `app:${target.app}`;
}

function decode(value: string): Target {
  const [kind, id = ""] = value.split(/:(.*)/s);
  return kind === "playlist" ? { kind: "playlist", playlist: id } : { kind: "app", app: id };
}

/** A playlist (rotates) or a single app. */
export function TargetSelect({
  id,
  label,
  value,
  playlists,
  apps,
  error,
  hint,
  className = "",
  onChange,
}: {
  readonly id: string;
  readonly label: string;
  readonly value: Target;
  readonly playlists: readonly Playlist[];
  readonly apps: readonly AppInfo[];
  readonly error?: string | undefined;
  readonly hint?: ReactNode;
  readonly className?: string;
  readonly onChange: (target: Target) => void;
}) {
  return (
    <Field label={label} htmlFor={id} error={error} hint={hint} className={className}>
      <Select id={id} value={encode(value)} invalid={Boolean(error)} onChange={(e) => { onChange(decode(e.target.value)); }}>
        <optgroup label="Playlists (rotate)">
          {value.kind === "playlist" && !playlists.some((p) => p.id === value.playlist) && (
            <option value={encode(value)}>{value.playlist} (missing)</option>
          )}
          {playlists.map((p) => (
            <option key={p.id} value={`playlist:${p.id}`}>
              ▸ {p.name}
            </option>
          ))}
        </optgroup>
        <optgroup label="One app">
          {value.kind === "app" && !apps.some((app) => app.id === value.app) && (
            <option value={encode(value)}>{value.app} (not installed)</option>
          )}
          {apps.map((a) => (
            <option key={a.id} value={`app:${a.id}`}>
              {a.manifest.name}
              {!a.enabled ? " (disabled)" : a.renderable ? "" : " (doesn’t fit this display)"}
            </option>
          ))}
        </optgroup>
      </Select>
    </Field>
  );
}

/** A collapsible list row: summary line, expands into an editor. */
export function EditorRow({
  open,
  onToggle,
  summary,
  marker,
  invalid,
  children,
}: {
  readonly open: boolean;
  readonly onToggle: () => void;
  readonly summary: ReactNode;
  readonly marker?: ReactNode;
  readonly invalid?: boolean;
  readonly children: ReactNode;
}) {
  return (
    <li className={`${open ? "bg-panel-850" : ""} ${invalid ? "border-l-2 border-l-red" : ""}`}>
      <div className="flex min-h-14 items-center gap-3 px-4 py-2.5">
        {marker}
        <button type="button" aria-expanded={open} onClick={onToggle} className="flex min-w-0 flex-1 items-center gap-3 text-left">
          <span className="min-w-0 flex-1">{summary}</span>
          <span aria-hidden="true" className={`font-mono text-xs text-ink-faint transition-transform ${open ? "rotate-90" : ""}`}>
            ▸
          </span>
        </button>
      </div>
      {open && <div className="border-t border-hairline/70 px-4 pt-3 pb-4">{children}</div>}
    </li>
  );
}
