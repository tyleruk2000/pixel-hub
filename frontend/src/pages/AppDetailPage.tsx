import { Gazette } from "../components/Gazette";
import { RailSetup } from "../components/RailSetup";
import { useEffect, useMemo, useState, type SyntheticEvent } from "react";
import { ApiError } from "../api/client";
import { ConfigLoader } from "../components/TargetAppSettings";
import { useScreens } from "../hooks/useScreens";
import { useUnsavedChanges } from "../hooks/useUnsavedChanges";
import type { AppInfo, DisplayTarget, LogLine } from "../api/types";
import { AppActions } from "../components/AppActions";
import { Attribution, ProviderList, SimBadge } from "../components/DataStatus";
import { AppGlyph } from "../components/icons";
import { TilesEditor } from "../components/integrations/TilesEditor";
import { MatrixPreview } from "../components/MatrixPreview";
import { NewsFeedPicker } from "../components/NewsFeedPicker";
import { SchemaForm } from "../components/SchemaForm";
import { Button, Loading, Notice, Panel, StatusTag, Toggle } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useLinkHandler } from "../hooks/useLocation";
import { useResource } from "../hooks/useResource";
import { appStatus } from "../lib/appStatus";
import { formatClock } from "../lib/format";
import { buildConfig, describeSchema, isDirty, toFormValues, type FormValue } from "../lib/schemaForm";

export function AppDetailPage({ appId, target }: { readonly appId: string; readonly target: DisplayTarget | null }) {
  const { api } = useApi();
  const { targets } = useScreens();
  const { resource, set } = useResource<AppInfo>(() => api.app(appId), `app:${appId}`, 15000);
  const onLink = useLinkHandler();
  // Held here so it survives the form re-mounting after a save.
  const [message, setMessage] = useState<Message | null>(null);

  useEffect(() => {
    document.title = `${resource.data?.manifest.name ?? appId} · PixelHub`;
  }, [resource.data, appId]);

  const back = (
    <div className="flex flex-wrap items-center justify-between gap-x-3">
      <a href="/apps" onClick={onLink} className="font-mono text-[11px] uppercase tracking-[0.14em] text-ink-dim hover:text-ink">
        ← Applications
      </a>
      {resource.data?.source === "builtin" && <a href={`/try?app=${appId}`} target="_blank" rel="noreferrer"
        className="inline-flex min-h-9 items-center text-sm text-amber hover:underline">View simulated sample ↗</a>}
    </div>
  );

  if (resource.status === "loading") return <>{back}<Loading /></>;
  if (!resource.data) {
    return (
      <>
        {back}
        <Notice tone="error" className="mt-4">
          {resource.error.status === 404 ? `There is no app called “${appId}”.` : resource.error.message}
        </Notice>
      </>
    );
  }
  if (target) {
    const app = resource.data;
    return <>
      {back}
      <div className="my-5 flex items-center gap-4">
        <AppGlyph icon={app.manifest.icon} art={app.manifest.icon_art} lit={app.enabled} className="size-10 shrink-0 self-start sm:size-12 sm:self-center" />
        <div className="min-w-0">
          <p className="label-engraved text-amber [overflow-wrap:anywhere]">{target.name} · This screen only</p>
          <h1 className="mt-1 text-2xl font-semibold text-ink">{app.manifest.name}</h1>
        </div>
      </div>
      {app.id==="valley" && <Gazette target={target.id}/>}
      {!app.enabled && <Notice className="mb-4">Disabled on the server. Select the main display to enable this app for all screens.</Notice>}
      <div className="grid items-start gap-4 lg:grid-cols-3">
        <Panel title="App settings" className="min-w-0 lg:col-span-2">
          <ConfigLoader target={target} app={app} onSaved={targets.reload} />
        </Panel>
        <Panel title="When to show">
          <p className="mb-3 text-sm text-ink-dim">{target.app === app.id ? "Showing now." : "Saving settings leaves the current content in place."}</p>
          <div className="flex flex-col gap-3 text-sm text-amber">
            <a href="/automation" onClick={onLink}>Edit weekly schedule →</a>
            <a href={`/devices/${target.id}`} onClick={onLink}>Set a single app or playlist →</a>
          </div>
        </Panel>
      </div>
    </>;
  }
  // Re-mount the form when the saved config changes, so it starts from the new values.
  return <AppDetail key={JSON.stringify(resource.data.config)} app={resource.data} onChange={set} back={back} message={message} setMessage={setMessage} />;
}

type Message = { readonly tone: "ok" | "error"; readonly text: string };

function AppDetail({
  app,
  onChange,
  back,
  message,
  setMessage,
}: {
  readonly app: AppInfo;
  readonly onChange: (app: AppInfo) => void;
  readonly back: React.ReactNode;
  readonly message: Message | null;
  readonly setMessage: (message: Message | null) => void;
}) {
  const { api } = useApi();
  const specs = useMemo(() => describeSchema(app.config_schema), [app.config_schema]);
  const loaded = useMemo(() => toFormValues(specs, app.config), [specs, app.config]);
  const [values, setValues] = useState<Record<string, FormValue>>(loaded);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [switching, setSwitching] = useState(false);
  const onLink = useLinkHandler();
  const status = appStatus(app);
  const dirty = isDirty(loaded, values);
  useUnsavedChanges(dirty);

  const change = (name: string, value: FormValue) => {
    setValues((v) => ({ ...v, [name]: value }));
    setErrors((current) => Object.fromEntries(Object.entries(current).filter(([key]) => key !== name)));
    setMessage(null);
  };

  const save = (event: SyntheticEvent) => {
    event.preventDefault();
    const { config, errors: local } = buildConfig(specs, values, loaded);
    setErrors(local);
    if (Object.keys(local).length) {
      setMessage({ tone: "error", text: "Correct the highlighted fields." });
      return;
    }
    setSaving(true);
    api.putAppConfig(app.id, config).then(
      (updated) => {
        setSaving(false);
        onChange(updated);
        setMessage({ tone: "ok", text: "Saved and applied." });
      },
      (e: unknown) => {
        setSaving(false);
        if (e instanceof ApiError) {
          setErrors({ ...e.fieldErrors });
          setMessage({ tone: "error", text: Object.keys(e.fieldErrors).length ? "The server rejected some values." : e.message });
        }
      },
    );
  };

  const toggle = (enabled: boolean) => {
    api.setAppEnabled(app.id, enabled).then(onChange, (e: unknown) => {
      setMessage({ tone: "error", text: e instanceof Error ? e.message : String(e) });
    });
  };

  const showNow = () => {
    setSwitching(true);
    api
      .selectApp(app.id)
      .then(() => api.app(app.id))
      .then(onChange)
      .catch((e: unknown) => {
        setMessage({ tone: "error", text: e instanceof Error ? e.message : String(e) });
      })
      .finally(() => {
        setSwitching(false);
      });
  };

  return (
    <>
      {back}
      <div className="mb-5 mt-4 flex flex-wrap items-center gap-4">
        <AppGlyph icon={app.manifest.icon} art={app.manifest.icon_art} lit={app.enabled} className="size-10 shrink-0 self-start sm:size-12 sm:self-center" />
        <div className="min-w-0 flex-1">
          <h1 className="text-2xl font-semibold tracking-tight text-ink wrap-anywhere">{app.manifest.name}</h1>
          <p className="mt-0.5 text-sm text-ink-dim">{app.manifest.description}</p>
          <Attribution text={app.manifest.attribution} url={app.manifest.attribution_url} className="mt-1" />
        </div>
        <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
          <StatusTag status={status.status}>{status.text}</StatusTag>
          <Toggle checked={app.enabled} onChange={toggle} label={`${app.manifest.name} enabled`} />
          <Button variant="primary" onClick={showNow} busy={switching} disabled={!app.enabled || !app.renderable || app.active} title={app.active ? "Already on the display" : undefined}>
            Show now
          </Button>
        </div>
      </div>

      <Notice className="mb-4">
        These defaults apply to every screen without custom settings. “Show now” changes the main display and its followers.
        <a href="/devices" className="ml-1 text-amber hover:underline">Manage one display →</a>
      </Notice>
      {app.id === "uk_rail" && <RailSetup local={false} />}
      {app.health.status !== "ok" && app.health.message && (
        <Notice tone={app.health.status === "failed" ? "error" : "warn"} className="mb-4">
          {app.health.message}
        </Notice>
      )}
      {!app.renderable && (
        <Notice tone="warn" className="mb-4">
          This app needs at least {app.manifest.min_width}×{app.manifest.min_height} pixels; the display is smaller.
        </Notice>
      )}

      {/* Controls first on phones; beside the form on wide screens. */}
      {app.id==="valley" && <Gazette/>}
      <div className="grid gap-4 lg:grid-cols-12 lg:grid-rows-[auto_1fr] lg:items-start lg:gap-5">
        {(app.actions?.length ?? 0) > 0 && (
          <Panel title="Controls" id="controls" className="lg:col-span-5 lg:col-start-8 lg:row-start-1" aside={app.running ? <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-green">Running</span> : undefined}>
            {app.enabled ? (
              <AppActions app={app} onChange={onChange} />
            ) : (
              <p className="text-sm text-ink-faint">Enable the app to use its controls.</p>
            )}
            <p className="mt-3 text-xs leading-relaxed text-ink-faint">
              Also on the Overview while this app is showing, over MQTT and the API, and from a touch display’s buttons.
            </p>
          </Panel>
        )}
        {app.id === "tiles" ? (
          <div className="min-w-0 lg:col-span-7 lg:col-start-1 lg:row-span-2 lg:row-start-1">
            <TilesEditor app={app} onSaved={onChange} message={message} setMessage={setMessage} />
          </div>
        ) : (
        <Panel title="Configuration" className="lg:col-span-7 lg:col-start-1 lg:row-span-2 lg:row-start-1" id="config">
          {specs.length === 0 ? (
            <p className="text-sm text-ink-faint">This app has no settings.</p>
          ) : (
            <form onSubmit={save} noValidate className="flex flex-col gap-5">
              {app.id === "feed" && <NewsFeedPicker values={values} onChange={change} disabled={saving} />}
              <SchemaForm appId={app.id} idPrefix={`cfg-${app.id}`} specs={specs} values={values} errors={errors} onChange={change} disabled={saving} />
              {message && <Notice tone={message.tone}>{message.text}</Notice>}
              <div className={`${dirty ? "sticky bottom-[calc(4rem+env(safe-area-inset-bottom))] z-10 lg:bottom-0" : ""} -mx-4 -mb-4 flex flex-wrap items-center gap-2 border-t border-hairline bg-panel-900 px-4 py-3`}>
                <Button type="submit" variant="primary" busy={saving} disabled={!dirty}>
                  Save
                </Button>
                <Button
                  variant="ghost"
                  disabled={!dirty || saving}
                  onClick={() => {
                    setValues(loaded);
                    setErrors({});
                    setMessage(null);
                  }}
                >
                  Revert
                </Button>
                <span className="ml-auto font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-faint">
                  {dirty ? "Unsaved changes" : "Saved"}
                </span>
              </div>
            </form>
          )}
        </Panel>
        )}
        <div className="flex min-w-0 flex-col gap-4 lg:col-span-5 lg:col-start-8 lg:gap-5">
          <Panel title="Preview · saved settings" bodyClassName="p-0">
            {app.renderable ? <MatrixPreview app={app.id} label={`Preview of ${app.manifest.name}`} /> : <p className="p-4 text-sm text-ink-faint">No preview at this display size.</p>}
          </Panel>
          {(app.manifest.required_providers?.length ?? 0) > 0 && (
            <Panel title="Data sources" aside={app.providers?.some((p) => p.source === "simulated") ? <SimBadge /> : undefined}>
              <ProviderList
                statuses={app.providers ?? []}
                empty="Data is fetched while the app is shown or previewed; nothing has been fetched since start-up."
              />
              <p className="mt-3 text-xs leading-relaxed text-ink-faint">
                Live or simulated data is chosen under{" "}
                <a href="/settings#data" onClick={onLink} className="text-ink-dim underline-offset-4 hover:text-ink hover:underline">
                  Settings → Data sources
                </a>
                .
              </p>
            </Panel>
          )}
          <AppLogs appId={app.id} />
          <Panel title="About">
            <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-sm">
              <dt className="text-ink-faint">Id</dt>
              <dd className="font-mono text-ink-dim">{app.id}</dd>
              <dt className="text-ink-faint">Version</dt>
              <dd className="font-mono text-ink-dim">{app.manifest.version}</dd>
              <dt className="text-ink-faint">Author</dt>
              <dd className="text-ink-dim">{app.manifest.author || "—"}</dd>
              <dt className="text-ink-faint">Source</dt>
              <dd className="text-ink-dim">{app.source === "builtin" ? "Built in" : "Local plugin"}</dd>
              <dt className="text-ink-faint">Minimum size</dt>
              <dd className="font-mono text-ink-dim">
                {app.manifest.min_width}×{app.manifest.min_height}
              </dd>
            </dl>
          </Panel>
        </div>
      </div>
    </>
  );
}

function AppLogs({ appId }: { readonly appId: string }) {
  const { api } = useApi();
  const { resource, reload } = useResource<LogLine[]>(() => api.appLogs(appId), `logs:${appId}`, 10000);
  const lines = resource.data ? [...resource.data].reverse() : [];
  return (
    <Panel
      title="Recent log"
      bodyClassName="p-0"
      aside={
        <Button size="sm" variant="ghost" onClick={reload}>
          Refresh
        </Button>
      }
    >
      {resource.status === "loading" ? (
        <div className="px-4"><Loading /></div>
      ) : lines.length === 0 ? (
        <p className="px-4 py-4 text-sm text-ink-faint">Nothing logged since start-up.</p>
      ) : (
        <ol className="max-h-64 overflow-y-auto bg-panel-950 px-4 py-2 font-mono text-[11.5px] leading-relaxed">
          {lines.map((line, i) => (
            <li key={`${line.at}-${i}`} className="grid grid-cols-[4.5rem_3.5rem_minmax(0,1fr)] gap-2">
              <span className="text-ink-faint">{formatClock(line.at)}</span>
              <span className={line.level === "error" || line.level === "critical" ? "text-red" : line.level === "warning" ? "text-amber" : "text-ink-faint"}>
                {line.level.toUpperCase()}
              </span>
              <span className="break-words text-ink-dim">{line.message}</span>
            </li>
          ))}
        </ol>
      )}
    </Panel>
  );
}
