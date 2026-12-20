import { useState, type Dispatch } from "react";
import type { AppInfo, AutomationSettings } from "../../api/types";
import { useApi } from "../../hooks/useApi";
import { useResource } from "../../hooks/useResource";
import { MAX_RULES, MAX_TRIGGERS, newRule, newTrigger, type Action } from "../../lib/automation/form";
import { DAYS } from "../../lib/automation/timeline";
import { Button, Field, Notice, Select } from "../ui";

interface Props {
  readonly apps: readonly AppInfo[];
  readonly settings: AutomationSettings;
  readonly independent: boolean;
  readonly hasLocation: boolean;
  readonly dispatch: Dispatch<Action>;
}

function Recipe({ settings, apps, independent, hasLocation, dispatch }: Props) {
  const { api } = useApi();
  const [condition, setCondition] = useState(independent ? "day" : "occupied");
  const [show, setShow] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [added, setAdded] = useState("");
  const sources = useResource(() => api.sources(), "ambient-hooks");
  const hooks = sources.resource.data?.sources.sources.filter((s) => s.kind === "webhook" && s.raise_event) ?? [];
  const weather = condition === "rain";
  const solar = condition === "day" || condition === "night";
  const activity = condition === "activity";
  const title = solar ? (condition === "day" ? "Daylight" : "After sunset") :
    weather ? "Wet weather" : activity ? "Household activity" : "Room occupied";
  const enabled = apps.filter((app) => app.enabled && app.renderable);
  const preferred = solar ? "living_city" : weather ? "weather" : activity ? "household" : "clock";
  const selected = enabled.find((app) => app.id === show) ?? enabled.find((app) => app.id === preferred) ?? enabled[0];
  const startId = start || (activity ? "appliance" : "occupied");
  const kind = weather ? "weather.rain" : `hook.${startId}`;
  const source = weather ? "weather" : "webhook";
  const duplicate = solar ? settings.rules.some((rule) => rule.name === title && rule.sun === condition) :
    settings.triggers.some((tr) => tr.source === source && tr.kind === kind);
  const limit = solar ? settings.rules.length >= MAX_RULES : settings.triggers.length >= MAX_TRIGGERS;
  const add = () => {
    if (!selected) return;
    if (condition === "day" || condition === "night") {
      dispatch({ type: "rule.add", rule: {
        ...newRule(settings, selected.id), name: title, days: DAYS, start: "00:00", end: "00:00",
        sun: condition, target: { kind: "app", app: selected.id },
      } });
    } else {
      dispatch({ type: "trigger.add", trigger: {
        ...newTrigger(settings), name: title, source, kind, action: { kind: "app", app: selected.id },
        hold_s: activity ? 60 : 300, max_hold_s: 3600,
        until_clear: weather || !!end, ends_kind: weather ? "weather.dry" : end ? `hook.${end}` : null,
      } });
    }
    setAdded(`${title} added to ${solar ? "schedule rules" : "event triggers"}. Review its priority before saving.`);
  };
  return (
    <div className="grid gap-3 pb-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="When" htmlFor="ambient-condition">
          <Select id="ambient-condition" value={condition} onChange={(e) => {
            setCondition(e.target.value); setStart(""); setEnd(""); setShow(""); setAdded("");
          }}>
            {!independent && <>
              <option value="occupied">A room becomes occupied</option>
              <option value="activity">A household activity starts</option>
              <option value="rain">Rain or storms start</option>
            </>}
            <option value="day">Between sunrise and sunset</option>
            <option value="night">Between sunset and sunrise</option>
          </Select>
        </Field>
        <Field label="Show app" htmlFor="ambient-app">
          <Select id="ambient-app" value={selected?.id ?? ""} onChange={(e) => { setShow(e.target.value); }}>
            {enabled.map((app) => <option key={app.id} value={app.id}>{app.manifest.name}</option>)}
          </Select>
        </Field>
      </div>
      {solar ? (
        <p className="text-sm text-ink-dim">
          {hasLocation ? "Uses daily sunrise and sunset at your saved location. Higher rules take priority."
            : "Paused until you add coordinates under Settings → Location."}
          {independent && " For sensor and weather triggers, open the main schedule. They also reach displays that follow main."}
        </p>
      ) : weather ? (
        <p className="text-sm text-ink-dim">
          Enable <a className="text-amber underline" href="/apps/weather?screen=main" target="_blank" rel="noreferrer">Weather → Notify rain</a> and set a location.
          Live weather changes interrupt main and its followers until a dry report or one hour. Simulated readings are ignored.
        </p>
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Start webhook" htmlFor="ambient-hook">
              <Select id="ambient-hook" value={start} onChange={(e) => { setStart(e.target.value); setEnd(""); }}>
                <option value="">Use ID {activity ? "appliance" : "occupied"}</option>
                {hooks.map((h) => <option key={h.id} value={h.id}>{h.name} · {h.id}</option>)}
              </Select>
            </Field>
            <Field label="End webhook" htmlFor="ambient-stop">
              <Select id="ambient-stop" value={end} onChange={(e) => { setEnd(e.target.value); }}>
                <option value="">Return after {activity ? "one minute" : "five minutes"}</option>
                {hooks.filter((h) => h.id !== startId).map((h) => <option key={h.id} value={h.id}>{h.name} · {h.id}</option>)}
              </Select>
            </Field>
          </div>
          {sources.resource.error && <Notice tone="error">{sources.resource.error.message}</Notice>}
          <p className="text-sm leading-relaxed text-ink-dim">
            {hooks.some((h) => h.id === startId) ? "Webhook ready." : <>Create a webhook with ID <strong>{startId}</strong> and enable Raise an event in{" "}
              <a href="/settings#sources" className="text-amber underline" target="_blank" rel="noreferrer">Custom sources</a>.</>}{" "}
            Have your {activity ? "appliance automation" : "occupancy sensor"} post only when the activity starts.
            Every delivery triggers main and its followers. {end && "A separate end signal restores the schedule, with a one-hour limit."}
          </p>
        </>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={add} disabled={!selected || duplicate || limit}>Add ambient {solar ? "rule" : "trigger"}</Button>
        {added ? <Notice tone="ok">{added}</Notice> : duplicate ? <span className="text-sm text-amber">Already in this schedule</span> :
          limit && <span className="text-sm text-amber">Remove an entry before adding another.</span>}
      </div>
    </div>
  );
}

export function Ambient(props: Props) {
  const [open, setOpen] = useState(false);
  return (
    <div className="mx-3 mb-3 rounded-xs border border-hairline bg-panel-950 px-3 sm:mx-4">
      <button type="button" aria-expanded={open} className="flex min-h-12 w-full flex-wrap items-center justify-between gap-2 text-left"
        onClick={() => { setOpen(!open); }}>
        <span className="font-semibold text-amber">Ambient Intelligence</span>
        <span className="text-xs text-ink-dim">{open ? "Close controls ↑" : props.independent ? "Daylight rules →" : "Occupancy, daylight, weather and activity →"}</span>
      </button>
      {open && <Recipe {...props} />}
    </div>
  );
}
