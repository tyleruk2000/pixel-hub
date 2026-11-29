import { useEffect, useMemo, useState } from "react";
import { ApiError } from "../api/client";
import type { AppInfo, Automation, PlaylistItem, RotationSettings } from "../api/types";
import { AppGlyph } from "../components/icons";
import { Lamp } from "../components/panel";
import { Button, Field, Loading, Notice, PageHeader, Panel, Select, TextInput, Toggle } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useNow } from "../hooks/useNow";
import { useResource } from "../hooks/useResource";
import { formatAge, formatDuration } from "../lib/format";
import { addItem, cycleSeconds, moveItem, removeItem, setDuration } from "../lib/playlist";

const MIN_DWELL = 5;
const MAX_DWELL = 86400;

interface Draft {
  readonly enabled: boolean;
  readonly dwell: string;
  readonly items: readonly PlaylistItem[];
}

const toDraft = (r: RotationSettings): Draft => ({ enabled: r.enabled, dwell: String(r.default_dwell_s), items: r.items });

function dwellError(text: string): string | null {
  if (!/^\d+$/.test(text.trim())) return "Whole seconds.";
  const n = Number(text);
  return n < MIN_DWELL || n > MAX_DWELL ? `${MIN_DWELL}–${MAX_DWELL} s.` : null;
}

export function AutomationPage() {
  const { api } = useApi();
  const automation = useResource<Automation>(() => api.automation(), "automation", 5000);
  const apps = useResource<AppInfo[]>(() => api.apps(), "apps");

  useEffect(() => {
    document.title = "Automation · PixelHub";
  }, []);

  if (!automation.resource.data || !apps.resource.data) {
    const error = automation.resource.error ?? apps.resource.error;
    return (
      <>
        <PageHeader kicker="Scheduling" title="Automation" />
        {error ? <Notice tone="error">{error.message}</Notice> : <Loading />}
      </>
    );
  }
  return <RotationEditor automation={automation.resource.data} apps={apps.resource.data} onSaved={automation.set} />;
}

function RotationEditor({ automation, apps, onSaved }: { readonly automation: Automation; readonly apps: readonly AppInfo[]; readonly onSaved: (a: Automation) => void }) {
  const { api } = useApi();
  const saved = useMemo(() => toDraft(automation.rotation), [automation.rotation]);
  const [draft, setDraft] = useState<Draft>(saved);
  const [adding, setAdding] = useState(apps[0]?.id ?? "");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const byId = useMemo(() => new Map(apps.map((a) => [a.id, a])), [apps]);
  const dirty = JSON.stringify(draft) !== JSON.stringify(saved);
  const dwell = Number(draft.dwell) || 0;

  const edit = (patch: Partial<Draft>) => {
    setDraft((d) => ({ ...d, ...patch }));
    setMessage(null);
  };

  const save = (next: Draft = draft) => {
    const local: Record<string, string> = {};
    const de = dwellError(next.dwell);
    if (de) local.default_dwell_s = de;
    next.items.forEach((item, i) => {
      if (item.duration_s !== null && (item.duration_s < MIN_DWELL || item.duration_s > MAX_DWELL)) local[`items.${i}.duration_s`] = `${MIN_DWELL}–${MAX_DWELL} s.`;
    });
    setErrors(local);
    if (Object.keys(local).length) return;
    setBusy(true);
    api.putRotation({ enabled: next.enabled, default_dwell_s: Number(next.dwell), items: next.items }).then(
      (result) => {
        setBusy(false);
        onSaved(result);
        setDraft(toDraft(result.rotation));
        setMessage({ tone: "ok", text: "Saved and applied." });
      },
      (e: unknown) => {
        setBusy(false);
        if (e instanceof ApiError) {
          setErrors({ ...e.fieldErrors });
          setMessage({ tone: "error", text: e.message });
        }
      },
    );
  };

  const playable = draft.items.filter((i) => byId.get(i.app)?.enabled);

  return (
    <>
      <PageHeader kicker="Scheduling" title="Automation" />
      <div className="grid gap-4 lg:grid-cols-12 lg:gap-5">
        <div className="flex min-w-0 flex-col gap-4 lg:col-span-8 lg:gap-5">
          <Panel
            title="Rotation"
            aside={
              <Toggle
                checked={draft.enabled}
                label="Rotation"
                disabled={busy}
                onChange={(enabled) => {
                  const next = { ...draft, enabled };
                  setDraft(next);
                  save(next);
                }}
              />
            }
          >
            <p className="mb-4 text-sm leading-relaxed text-ink-dim">
              Cycles the main display through the playlist. Disabled apps are skipped; choosing an app by hand turns
              rotation off.
            </p>
            <Field label="Default time on screen" htmlFor="dwell" error={errors.default_dwell_s} hint="Seconds, for items without their own time." className="max-w-56">
              <TextInput id="dwell" inputMode="numeric" value={draft.dwell} invalid={Boolean(errors.default_dwell_s)} onChange={(e) => { edit({ dwell: e.target.value }); }} />
            </Field>
          </Panel>

          <Panel title={`Playlist · ${draft.items.length} item${draft.items.length === 1 ? "" : "s"}`} bodyClassName="p-0" aside={<span className="font-mono text-[10.5px] text-ink-faint">cycle {formatDuration(cycleSeconds(playable, dwell))}</span>}>
            {draft.items.length === 0 ? (
              <p className="px-4 py-5 text-sm text-ink-faint">The playlist is empty. Add apps below.</p>
            ) : (
              <ol className="divide-y divide-hairline">
                {draft.items.map((item, index) => {
                  const app = byId.get(item.app);
                  const current = automation.status.mode === "rotation" && automation.status.playlist_index === index && !dirty;
                  const errorKey = `items.${index}.duration_s`;
                  return (
                    <li key={`${item.app}-${index}`} className={`flex flex-wrap items-center gap-3 px-4 py-3 ${current ? "bg-panel-850" : ""}`}>
                      <span className="w-5 font-mono text-xs text-ink-faint tabular-nums">{index + 1}</span>
                      <AppGlyph icon={app?.manifest.icon ?? "app"} lit={app?.enabled ?? false} className="size-8 shrink-0" />
                      <div className="min-w-[10rem] flex-1">
                        <p className="truncate text-sm text-ink">{app?.manifest.name ?? item.app}</p>
                        <p className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-faint">
                          {current ? <span className="text-green">On screen</span> : !app ? "Not installed" : app.enabled ? "Ready" : "Disabled · skipped"}
                        </p>
                      </div>
                      <div className="ml-auto flex items-center gap-1">
                        <label htmlFor={`dur-${index}`} className="sr-only">
                          Seconds for {app?.manifest.name ?? item.app}
                        </label>
                        <input
                          id={`dur-${index}`}
                          inputMode="numeric"
                          placeholder={draft.dwell || "—"}
                          value={item.duration_s ?? ""}
                          aria-invalid={Boolean(errors[errorKey]) || undefined}
                          title={errors[errorKey]}
                          onChange={(e) => {
                            const text = e.target.value.replace(/\D/g, "");
                            edit({ items: setDuration(draft.items, index, text ? Number(text) : null) });
                          }}
                          className="h-8 w-16 rounded-xs border border-hairline bg-panel-950 px-2 text-right font-mono text-sm text-ink aria-[invalid=true]:border-red/70"
                        />
                        <span className="font-mono text-[10.5px] text-ink-faint">s</span>
                      </div>
                      <div className="flex gap-1">
                        <Button size="sm" aria-label={`Move ${item.app} up`} disabled={index === 0} onClick={() => { edit({ items: moveItem(draft.items, index, -1) }); }}>
                          ↑
                        </Button>
                        <Button size="sm" aria-label={`Move ${item.app} down`} disabled={index === draft.items.length - 1} onClick={() => { edit({ items: moveItem(draft.items, index, 1) }); }}>
                          ↓
                        </Button>
                        <Button size="sm" variant="danger" aria-label={`Remove ${item.app}`} onClick={() => { edit({ items: removeItem(draft.items, index) }); }}>
                          ✕
                        </Button>
                      </div>
                      {errors[errorKey] && <p role="alert" className="w-full text-xs text-red">{errors[errorKey]}</p>}
                    </li>
                  );
                })}
              </ol>
            )}
            <div className="flex flex-wrap items-end gap-2 border-t border-hairline px-4 py-3">
              <Field label="Add app" htmlFor="add-app" className="min-w-40 flex-1">
                <Select id="add-app" value={adding} onChange={(e) => { setAdding(e.target.value); }}>
                  {apps.map((a) => <option key={a.id} value={a.id}>{a.manifest.name}{a.enabled ? "" : " (disabled)"}</option>)}
                </Select>
              </Field>
              <Button disabled={!adding || draft.items.length >= 50} onClick={() => { edit({ items: addItem(draft.items, adding) }); }}>
                Add
              </Button>
            </div>
          </Panel>
          {message && <Notice tone={message.tone}>{message.text}</Notice>}
          <div className="flex gap-2">
            <Button variant="primary" busy={busy} disabled={!dirty} onClick={() => { save(); }}>
              Save playlist
            </Button>
            <Button variant="ghost" disabled={!dirty || busy} onClick={() => { setDraft(saved); setErrors({}); }}>
              Revert
            </Button>
          </div>
        </div>
        <div className="flex min-w-0 flex-col gap-4 lg:col-span-4 lg:gap-5">
          <StatusPanel automation={automation} apps={byId} />
          <Panel title="Schedules & triggers">
            <p className="text-sm leading-relaxed text-ink-dim">
              Time-of-day schedules and event interruptions (an aircraft overhead, a race start) come in a later
              release. Today the display follows the rotation or your manual choice.
            </p>
          </Panel>
        </div>
      </div>
    </>
  );
}

function StatusPanel({ automation, apps }: { readonly automation: Automation; readonly apps: ReadonlyMap<string, AppInfo> }) {
  const now = useNow(1000);
  const { status } = automation;
  const next = status.next_change_at ? new Date(status.next_change_at).getTime() - now : null;
  const name = apps.get(status.active)?.manifest.name ?? status.active;
  return (
    <Panel title="Now">
      <dl className="flex flex-col gap-3 text-sm">
        <div className="flex items-center justify-between gap-3">
          <dt className="text-ink-faint">Showing</dt>
          <dd className="flex items-center gap-2 text-ink">
            <Lamp on colour="green" />
            {name}
          </dd>
        </div>
        <div className="flex justify-between gap-3">
          <dt className="text-ink-faint">Mode</dt>
          <dd className="font-mono text-xs uppercase tracking-[0.12em] text-ink-dim">
            {status.mode}
            {status.override ? ` · ${status.override.reason}` : ""}
          </dd>
        </div>
        <div className="flex justify-between gap-3">
          <dt className="text-ink-faint">On screen for</dt>
          <dd className="font-mono text-ink-dim tabular-nums">{formatAge(now - new Date(status.since).getTime())}</dd>
        </div>
        {next !== null && (
          <div className="flex justify-between gap-3">
            <dt className="text-ink-faint">Next switch</dt>
            <dd className="font-mono text-amber tabular-nums">in {formatAge(Math.max(0, next))}</dd>
          </div>
        )}
      </dl>
    </Panel>
  );
}
