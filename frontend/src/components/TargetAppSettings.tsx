import { RailSetup } from "./RailSetup";
import { useMemo, useState, type SyntheticEvent } from "react";
import { ApiError } from "../api/client";
import type { AppInfo, DisplayTarget, TargetAppConfig } from "../api/types";
import { TargetAppActions } from "./TargetAppActions";
import { confirmDiscard, useUnsavedChanges } from "../hooks/useUnsavedChanges";
import { useApi } from "../hooks/useApi";
import { useResource } from "../hooks/useResource";
import { buildConfig, describeSchema, isDirty, toFormValues, type FormValue } from "../lib/schemaForm";
import { SchemaForm } from "./SchemaForm";
import { NewsFeedPicker } from "./NewsFeedPicker";
import { Button, Field, Loading, Notice, Panel, Select } from "./ui";

type Message = { tone: "ok" | "error"; text: string } | null;

export function TargetAppSettings({ target, apps, onSaved }: {
  readonly target: DisplayTarget;
  readonly apps: readonly AppInfo[];
  readonly onSaved: () => void;
}) {
  const initial = target.assignment.kind === "app" ? target.assignment.app : target.app;
  const [selected, setSelected] = useState(apps.find((app) => app.id === initial)?.id ?? apps[0]?.id ?? "clock");
  const app = apps.find((item) => item.id === selected);
  return (
    <Panel title="App settings for this display" id="app-settings" className="scroll-mt-20">
      <p className="mb-4 text-sm leading-relaxed text-ink-dim">
        Choose an app to customise for {target.name}. Other displays keep their own settings.
        These settings apply whenever this display shows that app, including in a playlist or while following the main schedule.
      </p>
      <Field label="Application to configure" htmlFor="target-config-app">
        <Select id="target-config-app" value={selected} onChange={(event) => { if (confirmDiscard()) setSelected(event.target.value); }}>
          {apps.map((item) => <option key={item.id} value={item.id}>{item.manifest.name}{target.configured_apps.includes(item.id) ? " · customised" : ""}</option>)}
        </Select>
      </Field>
      {app && <ConfigLoader key={`${target.id}:${app.id}`} target={target} app={app} onSaved={onSaved} />}
    </Panel>
  );
}

export function ConfigLoader({ target, app, onSaved }: {
  readonly target: DisplayTarget;
  readonly app: AppInfo;
  readonly onSaved: () => void;
}) {
  const { api } = useApi();
  const { resource, set } = useResource(() => api.targetAppConfig(target.id, app.id), `target-config:${target.id}:${app.id}`);
  const [message, setMessage] = useState<Message>(null);
  if (!resource.data) return resource.error ? <Notice tone="error" className="mt-4">{resource.error.message}</Notice> : <Loading />;
  return <>
    {app.id === "uk_rail" && <RailSetup local />}
    <TargetAppActions key={String(resource.data.inherited)} target={target} app={app} />
    <ConfigForm key={JSON.stringify(resource.data)} target={target} app={app} saved={resource.data} message={message} setMessage={setMessage} onSaved={(next) => { set(next); onSaved(); }} />
  </>;
}

function ConfigForm({ target, app, saved, message, setMessage, onSaved }: {
  readonly target: DisplayTarget;
  readonly app: AppInfo;
  readonly saved: TargetAppConfig;
  readonly message: Message;
  readonly setMessage: (message: Message) => void;
  readonly onSaved: (saved: TargetAppConfig) => void;
}) {
  const { api } = useApi();
  const specs = useMemo(() => describeSchema(app.config_schema), [app.config_schema]);
  const loaded = useMemo(() => toFormValues(specs, saved.config), [specs, saved.config]);
  const [values, setValues] = useState<Record<string, FormValue>>(loaded);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const dirty = isDirty(loaded, values);
  const change = (name: string, value: FormValue) => {
    setValues((current) => ({ ...current, [name]: value }));
    setErrors((current) => Object.fromEntries(Object.entries(current).filter(([key]) => key !== name)));
    setMessage(null);
  };
  useUnsavedChanges(dirty);
  const failed = (error: unknown) => {
    setBusy(false);
    setErrors(error instanceof ApiError ? { ...error.fieldErrors } : {});
    setMessage({ tone: "error", text: error instanceof Error ? error.message : String(error) });
  };
  const save = (event: SyntheticEvent) => {
    event.preventDefault();
    const result = buildConfig(specs, values, loaded);
    setErrors(result.errors);
    if (Object.keys(result.errors).length) return;
    setBusy(true);
    api.putTargetAppConfig(target.id, app.id, result.config).then((next) => {
      setBusy(false);
      setMessage({ tone: "ok", text: "Saved for this display only." });
      onSaved(next);
    }, failed);
  };
  const reset = () => {
    if (!window.confirm(`Remove the custom settings for ${app.manifest.name} on ${target.name} and use shared settings?`)) return;
    setBusy(true);
    api.resetTargetAppConfig(target.id, app.id).then((next) => {
      setBusy(false);
      setMessage({ tone: "ok", text: "This display now follows the shared app settings." });
      onSaved(next);
    }, failed);
  };
  return (
    <form className="mt-4 flex flex-col gap-4" onSubmit={save}>
      <p className="font-mono text-xs text-amber">{saved.inherited ? "Using shared settings" : `Custom settings for ${target.name}`}</p>
      <p className="text-xs text-ink-faint">{saved.inherited ? "Changes below create a separate configuration for this display when you save." : "These values stay independent of the main display’s defaults. Use shared settings to remove this custom configuration."}</p>
      {app.id === "feed" && <NewsFeedPicker values={values} onChange={change} disabled={busy} />}
      {specs.length > 0 ? <SchemaForm appId={app.id} idPrefix={`target-${target.id}-${app.id}`} specs={specs} values={values} errors={errors} onChange={change} disabled={busy} /> : <p className="text-sm text-ink-faint">This app has no configurable settings.</p>}
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" busy={busy} disabled={!saved.inherited && !dirty}>Save for this display</Button>
        {!saved.inherited && <Button type="button" onClick={reset} disabled={busy}>Use shared settings</Button>}
      </div>
    </form>
  );
}
