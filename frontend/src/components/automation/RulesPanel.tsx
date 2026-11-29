import type { Dispatch } from "react";
import type { AppInfo, AutomationSettings, SchedulerStatus, Target } from "../../api/types";
import { errorIndices, errorsUnder, MAX_RULES, newRule, type Action } from "../../lib/automation/form";
import { describeDays, overlapWarnings } from "../../lib/automation/timeline";
import { Button, Field, Panel, TextInput, Toggle } from "../ui";
import { DayPicker, EditorRow, TargetSelect, TimeField } from "./controls";
import { ruleColour, WeekTimeline } from "./WeekTimeline";

export function targetLabel(target: Target, settings: AutomationSettings, name: (app: string) => string): string {
  if (target.kind === "app") return name(target.app);
  return `▸ ${settings.playlists.find((p) => p.id === target.playlist)?.name ?? target.playlist}`;
}

/** The weekly timeline, the rule list in priority order with an inline editor, and the default. */
export function RulesPanel({
  settings,
  dispatch,
  apps,
  name,
  errors,
  status,
  timeZone,
  open,
  onOpen,
}: {
  readonly settings: AutomationSettings;
  readonly dispatch: Dispatch<Action>;
  readonly apps: readonly AppInfo[];
  readonly name: (app: string) => string;
  readonly errors: Readonly<Record<string, string>>;
  readonly status: SchedulerStatus;
  readonly timeZone: string;
  readonly open: number | null;
  readonly onOpen: (index: number | null) => void;
}) {
  const warnings = overlapWarnings(settings.rules);
  const invalid = errorIndices(errors, "rules");
  const defaultLabel = `Default · ${targetLabel(settings.default, settings, name).replace("▸ ", "")}`;

  return (
    <Panel title="Schedule" id="schedule" bodyClassName="p-0" aside={<span className="font-mono text-[10.5px] text-ink-faint">{timeZone}</span>}>
      <div className="border-b border-hairline px-3 py-4 sm:px-4">
        <WeekTimeline rules={settings.rules} night={settings.night} timeZone={timeZone} defaultLabel={defaultLabel} selected={open} onSelect={onOpen} />
      </div>
      {settings.rules.length === 0 ? (
        <p className="px-4 py-5 text-sm leading-relaxed text-ink-faint">
          No rules yet: the display shows the default all week. Add a rule such as “weekdays 06:30–08:30 → Morning”.
        </p>
      ) : (
        <ol className="divide-y divide-hairline" aria-label="Schedule rules, highest priority first">
          {settings.rules.map((rule, index) => {
            const err = errorsUnder(errors, `rules.${index}.`);
            const ruleWarnings = warnings.get(index) ?? [];
            const live = status.rule === rule.id;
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
                    <span className={`flex items-center gap-2 truncate text-sm ${rule.enabled ? "text-ink" : "text-ink-faint line-through"}`}>
                      {rule.name}
                      {live && <span className="font-mono text-[9.5px] uppercase tracking-[0.14em] text-green no-underline">● Now</span>}
                      {ruleWarnings.length > 0 && <span className="font-mono text-[9.5px] uppercase tracking-[0.14em] text-amber">⚠ Overlap</span>}
                    </span>
                    <span className="block truncate font-mono text-[10.5px] uppercase tracking-[0.1em] text-ink-faint">
                      {describeDays(rule.days)} · {rule.start}–{rule.end}
                      {rule.end <= rule.start ? " (+1)" : ""} → {targetLabel(rule.target, settings, name)}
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
                    error={err["target.playlist"] ?? err["target.app"] ?? err.target}
                    onChange={(target) => { dispatch({ type: "rule.update", index, patch: { target } }); }}
                  />
                  <div className="sm:col-span-2">
                    <DayPicker value={rule.days} error={err.days} onChange={(days) => { dispatch({ type: "rule.update", index, patch: { days } }); }} />
                  </div>
                  <div className="grid grid-cols-2 gap-3 sm:col-span-2 sm:max-w-sm">
                    <TimeField id={`rule-${index}-start`} label="From" value={rule.start} error={err.start} onChange={(start) => { dispatch({ type: "rule.update", index, patch: { start } }); }} />
                    <TimeField id={`rule-${index}-end`} label="Until" value={rule.end} error={err.end} onChange={(end) => { dispatch({ type: "rule.update", index, patch: { end } }); }} />
                  </div>
                  <p className="text-xs leading-relaxed text-ink-faint sm:col-span-2">
                    {rule.end === rule.start
                      ? "Runs all day."
                      : rule.end < rule.start
                        ? "Ends the next morning: the days are when it starts."
                        : "Times are local to the display's time zone."}{" "}
                    Rules higher in the list win where they overlap.
                  </p>
                  {err[""] && <p role="alert" className="text-xs text-red sm:col-span-2">{err[""]}</p>}
                  {ruleWarnings.map((w) => (
                    <p key={w} className="border-l-2 border-amber bg-panel-950 px-2.5 py-1.5 text-xs text-amber sm:col-span-2">
                      {w}
                    </p>
                  ))}
                </div>
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  <Toggle checked={rule.enabled} label={`Rule ${rule.name}`} onChange={(enabled) => { dispatch({ type: "rule.update", index, patch: { enabled } }); }} />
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
      )}
      <div className="flex flex-wrap items-end gap-3 border-t border-hairline px-4 py-3">
        <TargetSelect
          id="default-target"
          label="When no rule applies"
          value={settings.default}
          playlists={settings.playlists}
          apps={apps}
          error={errors["default.playlist"] ?? errors["default.app"]}
          className="min-w-48 flex-1"
          onChange={(target) => { dispatch({ type: "default", target }); }}
        />
        <Button
          variant="primary"
          disabled={settings.rules.length >= MAX_RULES}
          onClick={() => {
            dispatch({ type: "rule.add", rule: newRule(settings, apps[0]?.id ?? "clock") });
            onOpen(settings.rules.length);
          }}
        >
          + Add rule
        </Button>
      </div>
    </Panel>
  );
}
