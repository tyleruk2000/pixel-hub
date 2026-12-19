import type { Dispatch } from "react";
import type { AppInfo, AutomationSettings, EventTrigger, TriggerAction } from "../../api/types";
import { errorIndices, errorsUnder, MAX_TRIGGERS, newTrigger, priorityName, PRIORITY_LEVELS, type Action } from "../../lib/automation/form";
import { Button, Field, Panel, Select, TextInput, Toggle } from "../ui";
import { DayPicker, EditorRow, NumberField, SunField, TimeField } from "./controls";

const OTHER = "__other__";

export function PrioritySwitch({ value, onChange, label }: { readonly value: number; readonly onChange: (value: number) => void; readonly label: string }) {
  const current = priorityName(value);
  return (
    <div role="radiogroup" aria-label={label} className="grid grid-cols-4 gap-1">
      {PRIORITY_LEVELS.map((level) => {
        const on = level.name === current;
        const colour = level.name === "critical" ? "text-red border-red/60" : level.name === "high" ? "text-amber border-amber-dim" : "text-ink border-hairline-strong";
        return (
          <button
            key={level.name}
            type="button"
            role="radio"
            aria-checked={on}
            onClick={() => { onChange(level.value); }}
            className={`h-9 rounded-xs border font-mono text-[10.5px] uppercase tracking-[0.1em] transition-colors ${on ? `bg-panel-700 ${colour}` : "border-hairline bg-panel-950 text-ink-faint hover:text-ink-dim"}`}
          >
            {level.name}
          </button>
        );
      })}
    </div>
  );
}

function actionLabel(action: TriggerAction, name: (app: string) => string): string {
  if (action.kind === "alert") return "alert screen";
  return action.app ? name(action.app) : "the app that sent it";
}

function encodeAction(action: TriggerAction): string {
  return action.kind === "alert" ? "alert" : action.app ? `app:${action.app}` : "source";
}

function decodeAction(value: string): TriggerAction {
  if (value === "alert") return { kind: "alert" };
  if (value === "source") return { kind: "app", app: null };
  return { kind: "app", app: value.slice(4) };
}

function summary(trigger: EventTrigger, name: (app: string) => string): string {
  const source = trigger.source ? name(trigger.source) : "any source";
  const kind = trigger.kind ?? "any kind";
  const hold = trigger.until_clear ? "while it lasts" : `${trigger.hold_s} s`;
  const announce = trigger.announce_s > 0 ? ` · announce ${trigger.announce_s} s` : "";
  const sun = trigger.sun ? trigger.sun === "day" ? " · daylight" : " · after dark" : "";
  return `${source} · ${kind}${sun} · ≥ ${priorityName(trigger.min_priority)} → ${actionLabel(trigger.action, name)} · ${hold}${announce}`;
}

const STARTERS = [
  {
    name: "Rain starts", source: "weather", kind: "weather.rain", ends_kind: "weather.dry",
    hint: "Enable Notify rain in Weather and choose a location. Live rain, drizzle or storms start the alert. A dry report ends it early.",
  },
  {
    name: "Upcoming meeting", source: "agenda", kind: "agenda.starting_soon", ends_kind: null,
    hint: "Connect a calendar and set Notify minutes above zero in Agenda. Only upcoming timed events qualify.",
  },
  {
    name: "Tile threshold", source: "tiles", kind: "threshold", ends_kind: null,
    hint: "Enable Raise an event on a tile. The alert starts when its reading enters the alert band.",
  },
] as const;

/** Event triggers in order: the first enabled match handles an event. */
export function TriggersPanel({
  settings,
  hasLocation,
  dispatch,
  apps,
  name,
  errors,
  open,
  onOpen,
}: {
  readonly settings: AutomationSettings;
  readonly hasLocation: boolean;
  readonly dispatch: Dispatch<Action>;
  readonly apps: readonly AppInfo[];
  readonly name: (app: string) => string;
  readonly errors: Readonly<Record<string, string>>;
  readonly open: number | null;
  readonly onOpen: (index: number | null) => void;
}) {
  const invalid = errorIndices(errors, "triggers");
  const appIds = new Set(apps.map((a) => a.id));
  function add(trigger: Omit<EventTrigger, "id">) {
    dispatch({ type: "trigger.add", trigger });
    onOpen(settings.triggers.length);
  }
  return (
    <Panel title="Event triggers" id="triggers" bodyClassName="p-0">
      <p className="border-b border-hairline px-4 py-3 text-sm leading-relaxed text-ink-dim">
        Apps raise events (an aircraft overhead, a race start, a service down). A matching trigger interrupts the display,
        then it returns to what the schedule says. Higher priority interrupts lower; others wait their turn.
      </p>
      <div className="flex flex-wrap gap-2 border-b border-hairline px-4 py-3" role="group" aria-label="Trigger starters">
        {STARTERS.filter((s) => appIds.has(s.source)).map(({ name, source, kind, ends_kind }) => (
          <Button key={source} size="sm" disabled={settings.triggers.length >= MAX_TRIGGERS}
            onClick={() => { add({ ...newTrigger(settings), name, source, kind, ends_kind, announce_s: 5,
              action: source === "tiles" ? { kind: "alert" } : { kind: "app", app: null } }); }}>
            {name}
          </Button>
        ))}
      </div>
      {settings.triggers.length > 0 && (
        <ol className="divide-y divide-hairline" aria-label="Event triggers, first match wins">
          {settings.triggers.map((trigger, index) => {
            const err = errorsUnder(errors, `triggers.${index}.`);
            const update = (patch: Partial<Omit<EventTrigger, "id">>) => {
              dispatch({ type: "trigger.update", index, patch });
            };
            const starter = STARTERS.find((s) => s.source === trigger.source && s.kind === trigger.kind);
            const customSource = trigger.source !== null && !appIds.has(trigger.source);
            return (
              <EditorRow
                key={trigger.id}
                open={open === index}
                invalid={invalid.has(index)}
                onToggle={() => { onOpen(open === index ? null : index); }}
                marker={<span className={`w-5 text-center font-mono text-[11px] ${trigger.enabled ? (trigger.action.kind === "alert" ? "text-red" : "text-amber") : "text-ink-faint"}`}>⚑</span>}
                summary={
                  <>
                    <span className={`block truncate text-sm ${trigger.enabled ? "text-ink" : "text-ink-faint line-through"}`}>{trigger.name}</span>
                    <span className="block truncate font-mono text-[10.5px] uppercase tracking-[0.1em] text-ink-faint">{summary(trigger, name)}</span>
                  </>
                }
              >
                <div className="grid gap-4 sm:grid-cols-2">
                  {starter && (
                    <p className="border-l-2 border-amber bg-panel-950 px-3 py-2 text-xs leading-relaxed text-ink-dim sm:col-span-2">
                      {starter.hint}{" "}
                      <a className="text-amber underline" href={`/apps/${starter.source}`} target="_blank" rel="noreferrer">
                        Open {name(starter.source)} settings ↗
                      </a>
                    </p>
                  )}
                  <Field label="Name" htmlFor={`tr-${index}-name`} error={err.name}>
                    <TextInput id={`tr-${index}-name`} value={trigger.name} maxLength={40} invalid={Boolean(err.name)} onChange={(e) => { update({ name: e.target.value }); }} />
                  </Field>
                  <Field label="Then show" htmlFor={`tr-${index}-action`} error={err["action.app"]}>
                    <Select id={`tr-${index}-action`} value={encodeAction(trigger.action)} invalid={Boolean(err["action.app"])} onChange={(e) => { update({ action: decodeAction(e.target.value) }); }}>
                      <option value="source">The app that sent it</option>
                      <option value="alert">Alert screen (title and detail)</option>
                      <optgroup label="A specific app">
                        {apps.map((a) => <option key={a.id} value={`app:${a.id}`}>{a.manifest.name}</option>)}
                      </optgroup>
                    </Select>
                  </Field>
                  <Field label="From" htmlFor={`tr-${index}-source`} error={err.source} hint={customSource ? undefined : "Apps that a trigger listens to keep running in the background."}>
                    <Select id={`tr-${index}-source`} value={customSource ? OTHER : (trigger.source ?? "")} onChange={(e) => { update({ source: e.target.value === OTHER ? "webhook" : e.target.value || null }); }}>
                      <option value="">Any source</option>
                      {apps.map((a) => <option key={a.id} value={a.id}>{a.manifest.name}</option>)}
                      <option value={OTHER}>Integration (by id)…</option>
                    </Select>
                  </Field>
                  {customSource && (
                    <Field label="Integration id" htmlFor={`tr-${index}-custom`} hint="The source sent with POST /api/events.">
                      <TextInput id={`tr-${index}-custom`} value={trigger.source} onChange={(e) => { update({ source: e.target.value.trim().toLowerCase() || null }); }} />
                    </Field>
                  )}
                  <Field label="Kind" htmlFor={`tr-${index}-kind`} error={err.kind} hint="Blank matches any, e.g. overhead, race-start.">
                    <TextInput id={`tr-${index}-kind`} value={trigger.kind ?? ""} placeholder="any" invalid={Boolean(err.kind)} onChange={(e) => { update({ kind: e.target.value.trim().toLowerCase() || null }); }} />
                  </Field>
                  <div className="flex flex-col gap-1.5 sm:col-span-2">
                    <span className="font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">At least</span>
                    <PrioritySwitch label="Minimum priority" value={trigger.min_priority} onChange={(min_priority) => { update({ min_priority }); }} />
                  </div>
                  <div className="grid grid-cols-2 gap-3 sm:col-span-2 lg:grid-cols-4">
                    <NumberField id={`tr-${index}-hold`} label="Show for" unit="s" min={5} max={3600} value={trigger.hold_s} error={err.hold_s} onChange={(hold_s) => { update({ hold_s }); }} />
                    <NumberField id={`tr-${index}-max`} label="At most" unit="s" min={5} max={86400} value={trigger.max_hold_s} error={err.max_hold_s ?? err[""]} onChange={(max_hold_s) => { update({ max_hold_s }); }} />
                    <NumberField id={`tr-${index}-cooldown`} label="Cooldown" unit="s" min={0} max={86400} value={trigger.cooldown_s} error={err.cooldown_s} onChange={(cooldown_s) => { update({ cooldown_s }); }} />
                    <NumberField id={`tr-${index}-debounce`} label="Debounce" unit="s" min={0} max={3600} value={trigger.debounce_s} error={err.debounce_s} onChange={(debounce_s) => { update({ debounce_s }); }} />
                  </div>
                  <p className="text-xs leading-relaxed text-ink-faint sm:col-span-2">
                    Repeats of the same event extend it up to “at most”. After it fires, the trigger ignores new events for the
                    cooldown; repeats within the debounce window after it ends are dropped. Critical events skip both.
                  </p>
                  <div className="grid grid-cols-2 gap-3 sm:col-span-2 lg:grid-cols-4">
                    <NumberField
                      id={`tr-${index}-announce`}
                      label="Announce"
                      unit="s"
                      min={0}
                      max={30}
                      value={trigger.announce_s}
                      error={err.announce_s}
                      hint="A countdown on the current screen first, with Stay and Go now. 0: at once."
                      onChange={(announce_s) => { update({ announce_s }); }}
                    />
                    <Field label="Ends with" htmlFor={`tr-${index}-ends`} error={err.ends_kind} hint="A kind from the same source that ends it, e.g. left.">
                      <TextInput id={`tr-${index}-ends`} value={trigger.ends_kind ?? ""} placeholder="none" invalid={Boolean(err.ends_kind)} onChange={(e) => { update({ ends_kind: e.target.value.trim().toLowerCase() || null }); }} />
                    </Field>
                    <label className="inline-flex items-center gap-2 self-center text-xs text-ink-dim sm:col-span-2">
                      <input type="checkbox" checked={trigger.until_clear} onChange={(e) => { update({ until_clear: e.target.checked }); }} className="size-4 accent-[var(--color-amber)]" />
                      Only while it lasts (until the source clears it, at most “at most”)
                    </label>
                  </div>
                  <div className="flex flex-col gap-3 sm:col-span-2">
                    <SunField id={`tr-${index}-sun`} value={trigger.sun ?? null} hasLocation={hasLocation} onChange={(sun) => { update({ sun }); }} />
                    <DayPicker value={trigger.days} error={err.days} onChange={(days) => { update({ days }); }} />
                    <label className="inline-flex items-center gap-2 text-xs text-ink-dim">
                      <input
                        type="checkbox"
                        checked={trigger.active_from !== null}
                        onChange={(e) => { update(e.target.checked ? { active_from: "08:00", active_until: "22:00" } : { active_from: null, active_until: null }); }}
                        className="size-4 accent-[var(--color-amber)]"
                      />
                      Only between certain times
                    </label>
                    {trigger.active_from !== null && trigger.active_until !== null && (
                      <div className="grid grid-cols-2 gap-3">
                        <TimeField id={`tr-${index}-from`} label="From" value={trigger.active_from} error={err.active_from ?? err[""]} onChange={(active_from) => { update({ active_from }); }} />
                        <TimeField id={`tr-${index}-until`} label="Until" value={trigger.active_until} error={err.active_until} onChange={(active_until) => { update({ active_until }); }} />
                      </div>
                    )}
                  </div>
                </div>
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  <Toggle checked={trigger.enabled} label={`Trigger ${trigger.name}`} onChange={(enabled) => { update({ enabled }); }} />
                  <label className="inline-flex items-center gap-2 text-xs text-ink-dim">
                    <input type="checkbox" checked={trigger.suppress_at_night} onChange={(e) => { update({ suppress_at_night: e.target.checked }); }} className="size-4 accent-[var(--color-amber)]" />
                    Quiet in night mode
                  </label>
                  <span className="flex-1" />
                  <Button size="sm" aria-label={`Raise ${trigger.name}`} disabled={index === 0} onClick={() => { dispatch({ type: "trigger.move", index, delta: -1 }); onOpen(index - 1); }}>↑</Button>
                  <Button size="sm" aria-label={`Lower ${trigger.name}`} disabled={index === settings.triggers.length - 1} onClick={() => { dispatch({ type: "trigger.move", index, delta: 1 }); onOpen(index + 1); }}>↓</Button>
                  <Button size="sm" variant="danger" onClick={() => { dispatch({ type: "trigger.remove", index }); onOpen(null); }}>Delete</Button>
                </div>
              </EditorRow>
            );
          })}
        </ol>
      )}
      <div className="grid gap-3 border-t border-hairline px-4 py-3 sm:grid-cols-[12rem_minmax(0,1fr)] sm:items-end">
        <NumberField
          id="takeover-gap"
          label="Minimum gap"
          unit="s"
          min={0}
          max={3600}
          value={settings.takeovers.min_gap_s}
          error={errors["takeovers.min_gap_s"]}
          onChange={(min_gap_s) => { dispatch({ type: "takeovers", patch: { min_gap_s } }); }}
        />
        <p className="text-xs leading-relaxed text-ink-faint">Between two takeovers, for every trigger: later events wait (critical ones do not). 0: no gap.</p>
      </div>
      <div className="flex border-t border-hairline px-4 py-3">
        <Button
          variant="primary"
          disabled={settings.triggers.length >= MAX_TRIGGERS}
          onClick={() => { add(newTrigger(settings)); }}
        >
          + Add trigger
        </Button>
      </div>
    </Panel>
  );
}
