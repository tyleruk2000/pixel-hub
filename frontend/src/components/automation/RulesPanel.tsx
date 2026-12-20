import { useMemo, useState, type Dispatch } from "react";
import type { AppInfo, AutomationSettings, ScheduleRule, SchedulerStatus, SunToday, Weekday } from "../../api/types";
import { errorIndices, errorsUnder, MAX_RULES, newRule, RAIL_APP, targetLabel, trainRule, type Action } from "../../lib/automation/form";
import { describeDays, previewWarnings, ruleColour, DAYS, WEEKEND } from "../../lib/automation/timeline";
import { Button, Field, Panel, TextInput, Toggle } from "../ui";
import { DayPicker, EditorRow, SunField, TargetSelect, TimeField } from "./controls";
import { useSchedulePreview } from "../../hooks/useSchedulePreview";
import { RuleDates } from "./RuleDates";
import { RulePresets } from "./RulePresets";
import { WeekTimeline } from "./WeekTimeline";
import { TimeMachine } from "./TimeMachine";
import { Ambient } from "./Ambient";

/** The weekly timeline, the rule list in priority order with an inline editor, and the default. */
export function RulesPanel({
  settings,
  dispatch,
  apps,
  name,
  errors,
  status,
  screen = "main",
  timeZone,
  sun,
  open,
  onOpen,
}: {
  readonly settings: AutomationSettings;
  readonly dispatch: Dispatch<Action>;
  readonly apps: readonly AppInfo[];
  readonly name: (app: string) => string;
  readonly errors: Readonly<Record<string, string>>;
  readonly status: Pick<SchedulerStatus, "mode" | "rule">;
  readonly screen?: string;
  readonly timeZone: string;
  readonly sun: SunToday | null;
  readonly open: number | null;
  readonly onOpen: (index: number | null) => void;
}) {
  const [day, setDay] = useState<Weekday | null>(null);
  const [week, setWeek] = useState(0);
  const independent = screen !== "main";
  const { plan, error } = useSchedulePreview(settings, screen, week);
  const conditional = settings.rules.some((rule) => rule.enabled && rule.sun);
  const warnings = useMemo(() => previewWarnings(plan, settings.rules), [plan, settings.rules]);
  const invalid = errorIndices(errors, "rules");
  const canAdd = settings.rules.length < MAX_RULES;
  const train = trainRule();
  const canStartTrains = apps.some((app) => app.id === RAIL_APP) && !settings.rules.some((rule) => rule.name === train.name);

  const edit = (index: number) => {
    onOpen(index);
    window.requestAnimationFrame(() => {
      const field = document.getElementById(`rule-${index}-name`);
      field?.scrollIntoView({ block: "center" });
      field?.focus({ preventScroll: true });
    });
  };

  const add = (rule: Omit<ScheduleRule, "id">) => {
    dispatch({ type: "rule.add", rule });
    setDay(rule.days[0] ?? null);
    edit(settings.rules.length);
  };

  const basicRule = () => ({ ...newRule(settings, apps[0]?.id ?? "clock"), target: plan?.fallback ?? settings.default });

  return (
    <Panel title={independent ? "Weekly schedule" : "Main display schedule"} id="schedule" className="scroll-mt-20" bodyClassName="p-0">
      <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-3 px-3 pt-4 pb-3 sm:px-4">
        <p className="max-w-lg text-sm leading-relaxed text-ink-dim">
          {independent
            ? "Choose what this screen shows each day. Playlists are shared, but each screen rotates at its own pace."
            : "The main display and devices set to Follow main use this schedule. Other screens can run their own schedules."}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" disabled={!canAdd} onClick={() => { add(basicRule()); }}>+ Add rule</Button>
          <a href={independent ? "/automation?screen=main#playlists" : "#playlists"} target={independent ? "_blank" : undefined} rel="noreferrer" className="inline-flex h-10 items-center rounded-xs border border-hairline bg-panel-800 px-3 font-mono text-[11px] uppercase tracking-[0.1em] text-ink-dim transition-colors hover:border-hairline-strong hover:text-ink">
            {independent ? "Shared playlists" : "Edit playlists"} <span aria-hidden="true" className="ml-1.5">{independent ? "↗" : "↓"}</span>
          </a>
        </div>
      </div>
      <TimeMachine apps={apps} timeZone={timeZone} />
      <Ambient apps={apps} settings={settings} dispatch={dispatch} independent={independent} hasLocation={!!sun} />
      <div className="flex flex-wrap items-center gap-2 px-3 pb-4 sm:px-4" aria-label="Rule starters" role="group">
        {canStartTrains && (
          <Button size="sm" disabled={!canAdd} onClick={() => { add(train); }}>
            Morning trains <span className="tracking-normal text-ink-dim">Mon–Fri · 09:00–10:00</span>
          </Button>
        )}
        <Button size="sm" disabled={!canAdd} onClick={() => { add({ ...basicRule(), name: "Weekend", days: WEEKEND, start: "10:00", end: "12:00" }); }}>
          Weekend rule
        </Button>
        <Button size="sm" disabled={!canAdd} onClick={() => { add({ ...basicRule(), name: "Evening clock", days: DAYS, start: "18:00", end: "23:00", target: { kind: "app", app: "clock" }, sun: sun ? "night" : null }); }}>
          Evening clock
        </Button>
      </div>
      <RulePresets settings={settings} name={name} add={add} remove={independent ? null : index => { dispatch({ type: "preset.remove", index }); }} />
      <div className="border-b border-hairline px-3 pb-4 sm:px-4">
        <WeekTimeline plan={plan} settings={settings} day={day} onDay={setDay} timeZone={timeZone} name={name} onSelect={edit}
          error={error} week={week} onWeek={next => { setWeek(next); if (next === 0) setDay(null); }} />
        <p className="pt-2 text-xs leading-relaxed text-ink-dim">
          EST · Week preview includes draft changes and shows playlists as a whole. {independent ? "This screen uses its own weekly rules after saving." : "Pins, events and diagnostics can temporarily take over."}
          {conditional && (sun ? " Sun conditions use each day’s local sunrise and sunset." : " Sun conditions are paused. Add coordinates in Settings → Location.")}
        </p>
      </div>
      {settings.rules.length === 0 ? (
        <p className="px-4 py-4 text-sm text-ink-dim">No scheduled rules. Add one to choose when an app or playlist plays.</p>
      ) : (
        <>
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 border-b border-hairline px-4 py-3">
            <h3 className="text-sm font-medium text-ink">Schedule rules</h3>
            <p className="text-xs text-ink-dim">Higher rules win when times overlap.</p>
          </div>
          <ol className="divide-y divide-hairline" aria-label="Schedule rules, highest priority first">
            {settings.rules.map((rule, index) => {
              const err = errorsUnder(errors, `rules.${index}.`);
              const ruleWarnings = warnings.get(index) ?? [];
              const live = status.mode === "schedule" && status.rule === rule.id;
              const skipped = rule.enabled && plan?.unavailable.includes(index);
              return (
                <EditorRow
                  key={rule.id}
                  open={open === index}
                  invalid={invalid.has(index)}
                  onToggle={() => {
                    onOpen(open === index ? null : index);
                  }}
                  marker={
                    <span className="flex w-5 flex-col items-center gap-1">
                      <span aria-hidden="true" className="size-2.5 rounded-xs" style={{ backgroundColor: rule.enabled ? ruleColour(index) : "transparent", border: rule.enabled ? undefined : `1px solid ${ruleColour(index)}` }} />
                      <span className="font-mono text-[9.5px] text-ink-faint tabular-nums">{index + 1}</span>
                    </span>
                  }
                  summary={
                    <>
                      <span className={`flex flex-wrap items-center gap-x-2 text-sm ${rule.enabled ? "text-ink" : "text-ink-faint line-through"}`}>
                        <span className="min-w-0 wrap-break-word">{rule.name || "Untitled rule"}</span>
                        {live && <span className="font-mono text-[9.5px] uppercase tracking-[0.14em] text-green no-underline">● Now</span>}
                        {skipped && <span className="font-mono text-[9.5px] uppercase tracking-[0.14em] text-amber">Unavailable</span>}
                        {ruleWarnings.length > 0 && <span className="font-mono text-[9.5px] uppercase tracking-[0.14em] text-amber">⚠ Overlap</span>}
                      </span>
                      <span className="flex flex-wrap gap-x-2 font-mono text-[10.5px] leading-relaxed text-ink-dim">
                        <span>{describeDays(rule.days)} · {rule.start}–{rule.end}{rule.end <= rule.start ? " (+1 day)" : ""}</span>
                        {(rule.start_date || rule.end_date) && <span>{rule.start_date || "Any date"} – {rule.end_date || "Ongoing"}</span>}
                        {rule.sun && <span>{rule.sun === "day" ? "Daylight" : "After dark"}</span>}
                        <span className="min-w-0 wrap-break-word">→ {targetLabel(rule.target, settings, name)}</span>
                      </span>
                    </>
                  }
                >
                  <div className="grid gap-4 sm:grid-cols-2">
                    <Field label="Name" htmlFor={`rule-${index}-name`} error={err.name}>
                      <TextInput id={`rule-${index}-name`} value={rule.name} maxLength={40} invalid={Boolean(err.name)} onChange={(e) => { dispatch({ type: "rule.update", index, patch: { name: e.target.value } }); }} />
                    </Field>
                    <TargetSelect
                      id={`rule-${index}-target`}
                      label="Shows"
                      value={rule.target}
                      playlists={settings.playlists}
                      apps={apps}
                      hint="Choose one app or a playlist to rotate several apps."
                      error={err["target.playlist"] ?? err["target.app"] ?? err.target}
                      onChange={(target) => { dispatch({ type: "rule.update", index, patch: { target } }); }}
                    />
                    <div className="sm:col-span-2">
                      <DayPicker value={rule.days} error={err.days} onChange={(days) => {
                        dispatch({ type: "rule.update", index, patch: { days } });
                        setDay((current) => current && days.includes(current) ? current : days[0] ?? null);
                      }} />
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                      <TimeField id={`rule-${index}-start`} label="From" value={rule.start} error={err.start} onChange={(start) => { dispatch({ type: "rule.update", index, patch: { start } }); }} />
                      <TimeField id={`rule-${index}-end`} label="Until" value={rule.end} error={err.end} onChange={(end) => { dispatch({ type: "rule.update", index, patch: { end } }); }} />
                    </div>
                    <SunField id={`rule-${index}-sun`} value={rule.sun ?? null} hasLocation={!!sun}
                      onChange={(sun) => { dispatch({ type: "rule.update", index, patch: { sun } }); }} />
                    <p className="text-xs leading-relaxed text-ink-dim sm:col-span-2">
                      {rule.end === rule.start
                        ? "Runs for 24 hours from the start time."
                        : rule.end < rule.start
                          ? "Ends the next day. The selected days are when it starts."
                          : `Times are in ${timeZone}.`}
                    </p>
                    <RuleDates rule={rule} index={index} errors={err}
                      onChange={patch => { dispatch({ type: "rule.update", index, patch }); }} />
                    {skipped && (
                      <p className="border-l-2 border-amber bg-panel-950 px-2.5 py-1.5 text-xs text-amber sm:col-span-2">
                        {rule.target.kind === "playlist" ? "Add an enabled app that fits this display to this playlist to use the rule." : "This rule needs an enabled app that fits this display."}
                      </p>
                    )}
                    {err[""] && <p role="alert" className="text-xs text-red sm:col-span-2">{err[""]}</p>}
                    {ruleWarnings.map((w) => (
                      <p key={w} className="border-l-2 border-amber bg-panel-950 px-2.5 py-1.5 text-xs text-amber sm:col-span-2">
                        {w}
                      </p>
                    ))}
                  </div>
                  <div className="mt-4 flex flex-wrap items-center gap-2">
                    <Toggle checked={rule.enabled} label={`Rule ${rule.name}`} onChange={(enabled) => { dispatch({ type: "rule.update", index, patch: { enabled } }); }} />
                    <Button size="sm" disabled={!canAdd} onClick={() => { add({ ...rule, name: `${rule.name.slice(0, 33)} copy` }); }}>Duplicate</Button>
                    {!independent && <Button size="sm" disabled={!rule.name.trim() || !plan || (settings.presets?.length ?? 0) >= MAX_RULES}
                      onClick={() => { dispatch({ type: "preset.add", rule }); }}>Save as preset</Button>}
                    <span className="flex-1" />
                    <Button size="sm" aria-label={`Raise ${rule.name}`} disabled={index === 0} onClick={() => { dispatch({ type: "rule.move", index, delta: -1 }); onOpen(index - 1); }}>
                      ↑ Higher
                    </Button>
                    <Button size="sm" aria-label={`Lower ${rule.name}`} disabled={index === settings.rules.length - 1} onClick={() => { dispatch({ type: "rule.move", index, delta: 1 }); onOpen(index + 1); }}>
                      ↓ Lower
                    </Button>
                    <Button size="sm" variant="danger" onClick={() => { dispatch({ type: "rule.remove", index }); onOpen(null); }}>
                      Delete
                    </Button>
                  </div>
                </EditorRow>
              );
            })}
          </ol>
        </>
      )}
      <div className="flex flex-wrap items-end gap-3 border-t border-hairline px-4 py-3">
        <TargetSelect
          id="default-target"
          label="When no rule applies"
          value={settings.default}
          playlists={settings.playlists}
          apps={apps}
          error={errors["default.playlist"] ?? errors["default.app"]}
          hint={plan?.idle ? `The selected default is unavailable. The display will use ${targetLabel(plan.fallback, settings, name)} between rules.` : undefined}
          className="w-full sm:max-w-sm"
          onChange={(target) => { dispatch({ type: "default", target }); }}
        />
      </div>
    </Panel>
  );
}
