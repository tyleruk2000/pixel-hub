import { useState } from "react";
import { ApiError } from "../../api/client";
import type { AppInfo, Assignment, Automation, AutomationSettings, DisplayTarget } from "../../api/types";
import { useApi } from "../../hooks/useApi";
import { useResource } from "../../hooks/useResource";
import { useUnsavedChanges } from "../../hooks/useUnsavedChanges";
import { reduce, targetLabel, type Action } from "../../lib/automation/form";
import { appName } from "../../lib/automation/status";
import { Button, Loading, Notice } from "../ui";
import { devicePlan, type Weekly } from "./devicePlan";
import { RulesPanel } from "./RulesPanel";

interface Props {
  readonly target: DisplayTarget;
  readonly onSaved: (target: DisplayTarget) => void;
}

export function DeviceSchedule({ target, onSaved }: Props) {
  const { api } = useApi();
  const automation = useResource(() => api.automation(), "automation", 15000);
  const apps = useResource(() => api.apps(), "apps", 15000);
  if (!automation.resource.data || !apps.resource.data) {
    const error = automation.resource.error ?? apps.resource.error;
    return error ? <Notice tone="error">{error.message}</Notice> : <Loading label="Loading schedule" />;
  }
  if (target.assignment.kind === "schedule") return null;
  return <Editor key={target.id} target={target} assignment={target.assignment} onSaved={onSaved}
    automation={automation.resource.data} apps={apps.resource.data} />;
}

interface Draft {
  readonly initial: Assignment;
  readonly plan: Weekly;
}

function Editor({ target, assignment, onSaved, automation, apps }: Props & {
  readonly assignment: Assignment;
  readonly automation: Automation;
  readonly apps: readonly AppInfo[];
}) {
  const { api } = useApi();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "error" | "ok"; text: string } | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { settings: main, timezone } = automation;
  const plan = draft?.plan ?? devicePlan(assignment, main);
  const dirty = draft !== null;
  useUnsavedChanges(dirty || busy);

  // The editor borrows the server's playlist library. Night mode and event overrides
  // belong to main. Only the independent rule list and default are sent on save.
  const settings: AutomationSettings = {
    ...main, default: plan.default, rules: plan.rules, night: { ...main.night, enabled: false },
  };
  const available = new Set(target.available_apps ?? []);
  const choices = apps.map((app) => ({ ...app, renderable: target.available_apps ? available.has(app.id) : app.renderable }));
  const byId = new Map(choices.map((app) => [app.id, app]));
  const name = (id: string) => appName(byId, id);
  const mode = assignment.kind === "weekly" ? "Weekly schedule"
    : assignment.kind === "main" ? "Following main" : targetLabel(assignment, settings, name);
  const next = assignment.kind === "main" ? automation.status.next_app : target.next_app;
  const change = assignment.kind === "main" ? automation.status.next_change_at : target.next_switch;
  const time = change ? new Intl.DateTimeFormat("en-GB", {
    timeZone: timezone, weekday: "short", hour: "2-digit", minute: "2-digit",
  }).format(new Date(change)) : null;

  function edit(next: Pick<AutomationSettings, "default" | "rules">) {
    setDraft({ initial: draft?.initial ?? assignment, plan: { kind: "weekly", default: next.default, rules: next.rules } });
    setMessage(null);
  }
  function dispatch(action: Action) {
    edit(reduce(settings, action));
  }
  function revert() {
    setDraft(null);
    setMessage(null);
    setErrors({});
    setOpen(null);
  }
  async function apply(nextAssignment: Assignment) {
    setBusy(true);
    try {
      const updated = await api.putTarget(target.id, { assignment: nextAssignment, expected_assignment: draft?.initial ?? assignment });
      revert();
      onSaved(updated);
      setMessage({ tone: "ok", text: nextAssignment.kind === "main" ? "Following the main display." : "Weekly schedule saved." });
    } catch (error) {
      const fields = error instanceof ApiError ? error.fieldErrors : {};
      setErrors(Object.fromEntries(Object.entries(fields).map(([path, value]) => [
        path.replace(/^assignment\.(weekly\.)?/, "").replace(/\.(app|playlist)\.\1$/, ".$1"), value,
      ])));
      setMessage({ tone: "error", text: error instanceof Error ? error.message : String(error) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <div className="surface flex min-w-0 flex-wrap items-center gap-x-6 gap-y-3 rounded-sm px-4 py-3">
        <div className="min-w-0 flex-1 basis-60">
          <p className="label-engraved wrap-anywhere text-amber">{mode}</p>
          <p className="mt-1.5 text-sm wrap-anywhere text-ink">
            Now · {target.app ? name(target.app) : "--"}
            <span className="mx-2 text-ink-faint">/</span>
            Next · {next ? name(next) : "--"}{time && <span className="text-ink-dim"> · {time}</span>}
          </p>
        </div>
        {assignment.kind !== "main" && (
          <Button disabled={busy} onClick={() => {
            if (window.confirm(`Replace the current assignment and any draft on ${target.name} with Follow main? This removes this screen’s own schedule.`)) {
              void apply({ kind: "main" });
            }
          }}>Follow main</Button>
        )}
      </div>

      {assignment.kind !== "weekly" && (
        <div className="flex flex-wrap items-center gap-3">
          <p className="min-w-0 flex-1 basis-60 text-sm leading-relaxed text-ink-dim">
            Add a rule below to start a separate schedule. This screen keeps its current assignment until you save.
          </p>
          {!dirty && main.rules.length > 0 && <Button size="sm" disabled={busy} onClick={() => { edit(main); }}>Copy main schedule</Button>}
        </div>
      )}
      <fieldset disabled={busy} className="min-w-0" aria-label="Screen schedule">
        <RulesPanel screen={target.id} settings={settings} dispatch={dispatch} apps={choices} name={name} errors={errors}
          status={{ mode: "schedule", rule: dirty ? null : target.schedule_rule ?? null }}
          timeZone={timezone} sun={automation.sun} open={open} onOpen={setOpen} />
      </fieldset>
      {(dirty || message) && (
        <div className="surface sticky bottom-20 z-20 flex flex-wrap items-center gap-3 rounded-sm border-amber-dim/60 px-4 py-3 shadow-lg lg:bottom-4">
          <span role={message?.tone === "error" ? "alert" : "status"}
            className={`min-w-0 flex-1 basis-48 text-sm wrap-anywhere ${message?.tone === "error" ? "text-red" : message ? "text-green" : "text-amber"}`}>
            {message?.text ?? `Unsaved schedule · ${target.name}`}
          </span>
          {dirty && <>
            <Button variant="ghost" disabled={busy} onClick={revert}>Revert</Button>
            <Button variant="primary" busy={busy} onClick={() => { void apply(plan); }}>Save and apply</Button>
          </>}
        </div>
      )}
    </div>
  );
}
