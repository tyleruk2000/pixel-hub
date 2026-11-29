import type { Dispatch } from "react";
import type { AppInfo, AutomationSettings, SunToday } from "../../api/types";
import { useLinkHandler } from "../../hooks/useLocation";
import { useNow } from "../../hooks/useNow";
import { brightnessProfile, type SunMinutes } from "../../lib/automation/brightness";
import { errorsUnder, MAX_POINTS, type Action } from "../../lib/automation/form";
import { percent, toMinutes, zonedTime, zonedWeekMinute } from "../../lib/automation/timeline";
import { Button, Field, Panel, Select, Toggle } from "../ui";
import { NumberField, TimeField } from "./controls";

function Slider({ id, label, value, onChange }: { readonly id: string; readonly label: string; readonly value: number; readonly onChange: (v: number) => void }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <label htmlFor={id} className="flex justify-between font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">
        {label}
        <span className="text-amber tabular-nums">{value}%</span>
      </label>
      <input id={id} type="range" min={0} max={100} step={1} value={value} onChange={(e) => { onChange(Number(e.target.value)); }} className="h-8 w-full accent-[var(--color-amber)]" />
    </div>
  );
}

/** Quiet hours: dim, optionally one quiet app, and (per trigger) no interruptions. */
export function NightPanel({
  settings,
  dispatch,
  apps,
  errors,
  active,
}: {
  readonly settings: AutomationSettings;
  readonly dispatch: Dispatch<Action>;
  readonly apps: readonly AppInfo[];
  readonly errors: Readonly<Record<string, string>>;
  readonly active: boolean;
}) {
  const night = settings.night;
  const err = errorsUnder(errors, "night.");
  const update = (patch: Partial<typeof night>) => {
    dispatch({ type: "night", patch });
  };
  return (
    <Panel
      title="Night mode"
      id="night"
      aside={
        <span className="flex items-center gap-2">
          {active && <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-violet">● Now</span>}
          <Toggle checked={night.enabled} label="Night mode" onChange={(enabled) => { update({ enabled }); }} />
        </span>
      }
    >
      <div className={`grid gap-4 ${night.enabled ? "" : "opacity-60"}`}>
        <div className="grid grid-cols-2 gap-3">
          <TimeField id="night-start" label="From" value={night.start} error={err.start} onChange={(start) => { update({ start }); }} />
          <TimeField id="night-end" label="Until" value={night.end} error={err.end} onChange={(end) => { update({ end }); }} />
        </div>
        <div className="flex flex-col gap-2">
          <label className="inline-flex items-center gap-2 text-sm text-ink-dim">
            <input type="checkbox" checked={night.brightness !== null} onChange={(e) => { update({ brightness: e.target.checked ? 15 : null }); }} className="size-4 accent-[var(--color-amber)]" />
            Dim the display
          </label>
          {night.brightness !== null && <Slider id="night-brightness" label="Night brightness" value={night.brightness} onChange={(brightness) => { update({ brightness }); }} />}
        </div>
        <Field label="Show only" htmlFor="night-app" error={err.app} hint="A quiet app such as the clock; triggers set to stay quiet are held back unless critical.">
          <Select id="night-app" value={night.app ?? ""} invalid={Boolean(err.app)} onChange={(e) => { update({ app: e.target.value || null }); }}>
            <option value="">No change (follow the schedule)</option>
            {apps.map((a) => <option key={a.id} value={a.id}>{a.manifest.name}</option>)}
          </Select>
        </Field>
      </div>
    </Panel>
  );
}

function sunMinutes(sun: SunToday | null, timeZone: string): SunMinutes | null {
  if (!sun) return null;
  const minute = (iso: string | null) => (iso ? toMinutes(zonedTime(iso, timeZone)) : null);
  return { sunrise: minute(sun.sunrise), sunset: minute(sun.sunset), polar: sun.polar };
}

/** Brightness steps by time of day or around sunrise and sunset, with today's profile. */
export function BrightnessPanel({
  settings,
  dispatch,
  errors,
  sun,
  timeZone,
  fallback,
  current,
}: {
  readonly settings: AutomationSettings;
  readonly dispatch: Dispatch<Action>;
  readonly errors: Readonly<Record<string, string>>;
  readonly sun: SunToday | null;
  readonly timeZone: string;
  readonly fallback: number;
  readonly current: number;
}) {
  const onLink = useLinkHandler();
  const now = zonedWeekMinute(new Date(useNow(60_000)), timeZone).minute;
  const schedule = settings.brightness;
  const minutes = sunMinutes(sun, timeZone);
  const levels = brightnessProfile(schedule.points, minutes, fallback);
  const err = errorsUnder(errors, "brightness.");
  const usesSun = schedule.points.some((p) => p.at !== "time");

  return (
    <Panel
      title="Brightness schedule"
      id="brightness"
      aside={<Toggle checked={schedule.enabled} label="Brightness schedule" onChange={(enabled) => { dispatch({ type: "brightness", patch: { enabled } }); }} />}
    >
      <div className="mb-4 flex flex-col gap-1.5">
        <div className="relative h-14 overflow-hidden rounded-xs border border-hairline bg-panel-950" role="img" aria-label={`Today's brightness: ${levels.map((l) => `${l.brightness}%`).join(", ")}`}>
          {levels.map((l) => (
            <span
              key={l.start}
              className={`absolute bottom-0 border-t ${schedule.enabled ? "border-amber bg-amber/25" : "border-ink-faint bg-ink-faint/15"}`}
              style={{ left: `${percent(l.start)}%`, width: `${percent(l.end - l.start)}%`, height: `${Math.max(4, l.brightness)}%` }}
            />
          ))}
          {minutes?.sunrise != null && <SunMark minute={minutes.sunrise} label="☀︎↑" />}
          {minutes?.sunset != null && <SunMark minute={minutes.sunset} label="☀︎↓" />}
          <span aria-hidden="true" className="absolute inset-y-0 w-0.5 bg-amber shadow-[0_0_6px_var(--color-amber)]" style={{ left: `${percent(now)}%` }} />
        </div>
        <div className="flex justify-between font-mono text-[9.5px] text-ink-faint tabular-nums">
          <span>00</span>
          <span>06</span>
          <span>12</span>
          <span>18</span>
          <span>24</span>
        </div>
        <p className="font-mono text-[10.5px] uppercase tracking-[0.1em] text-ink-faint">
          Now <span className="text-amber tabular-nums">{current}%</span>
          {sun ? (
            sun.polar ? (
              <> · polar {sun.polar} today</>
            ) : (
              <>
                {" "}· sunrise <span className="text-ink-dim">{sun.sunrise ? zonedTime(sun.sunrise, timeZone) : "--"}</span> · sunset{" "}
                <span className="text-ink-dim">{sun.sunset ? zonedTime(sun.sunset, timeZone) : "--"}</span>
              </>
            )
          ) : null}
        </p>
        {!sun && (
          <p className={`text-xs ${usesSun ? "text-amber" : "text-ink-faint"}`}>
            Sunrise and sunset need a location.{" "}
            <a href="/settings" onClick={onLink} className="underline-offset-4 hover:underline">
              Set it in Settings →
            </a>
          </p>
        )}
      </div>
      <ol className="flex flex-col gap-3">
        {schedule.points.map((point, index) => {
          const pe = errorsUnder(err, `points.${index}.`);
          const update = (patch: Partial<typeof point>) => {
            dispatch({ type: "point.update", index, patch });
          };
          return (
            <li key={index} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] items-end gap-2 border-b border-hairline/60 pb-3 last:border-b-0">
              <Field label="From" htmlFor={`bp-${index}-at`} error={pe.at}>
                <Select id={`bp-${index}-at`} value={point.at} invalid={Boolean(pe.at)} onChange={(e) => { update({ at: e.target.value as typeof point.at }); }}>
                  <option value="time">A time</option>
                  <option value="sunrise">Sunrise</option>
                  <option value="sunset">Sunset</option>
                </Select>
              </Field>
              {point.at === "time" ? (
                <TimeField id={`bp-${index}-time`} label="At" value={point.time} error={pe.time} onChange={(time) => { update({ time }); }} />
              ) : (
                <NumberField id={`bp-${index}-offset`} label="Offset" unit="min" min={-180} max={180} value={point.offset_min} error={pe.offset_min} onChange={(offset_min) => { update({ offset_min }); }} />
              )}
              <Button size="sm" variant="ghost" aria-label={`Remove step ${index + 1}`} disabled={schedule.points.length <= 1} onClick={() => { dispatch({ type: "point.remove", index }); }}>
                ✕
              </Button>
              <div className="col-span-3">
                <Slider id={`bp-${index}-level`} label="Brightness" value={point.brightness} onChange={(brightness) => { update({ brightness }); }} />
              </div>
            </li>
          );
        })}
      </ol>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Button size="sm" disabled={schedule.points.length >= MAX_POINTS} onClick={() => { dispatch({ type: "point.add" }); }}>
          + Add step
        </Button>
        <p className="text-xs text-ink-faint">Each step holds until the next; night mode dims further.</p>
      </div>
    </Panel>
  );
}

function SunMark({ minute, label }: { readonly minute: number; readonly label: string }) {
  return (
    <span aria-hidden="true" className="absolute inset-y-0 border-l border-dashed border-ink-faint/70" style={{ left: `${percent(minute)}%` }}>
      <span className="absolute top-0.5 left-1 font-mono text-[9px] text-ink-faint">{label}</span>
    </span>
  );
}
