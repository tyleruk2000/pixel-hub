import { PanelThemePicker } from "../components/PanelThemePicker";
import { useEffect, useState, type SyntheticEvent } from "react";
import type { AppInfo, Assignment, Automation, OperatorEvent, DisplayTarget, TargetDiagnostics, TargetSettings } from "../api/types";
import { TargetAppSettings } from "../components/TargetAppSettings";
import { InputControls, PreviewControls } from "../components/InputControls";
import { DevicePreview } from "../components/DevicePreview";
import { DeviceLamp } from "../components/devices";
import { MatrixPreview } from "../components/MatrixPreview";
import { PanelButton } from "../components/panel";
import { Button, Field, Loading, Notice, PageHeader, Panel, Readout, Select, TextInput, Toggle } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { navigate, useLinkHandler } from "../hooks/useLocation";
import { useScreens } from "../hooks/useScreens";
import { useUnsavedChanges } from "../hooks/useUnsavedChanges";
import { useNow } from "../hooks/useNow";
import { useResource } from "../hooks/useResource";
import { emulatorPath, resolutionLabel, technologyLabel } from "../lib/devices";
import { formatAge, formatClock, formatDuration } from "../lib/format";

const REFRESH_CHOICES = [30, 60, 120, 300, 600, 900, 1800, 3600];
const FRAME_RATES = [1, 2, 5, 10, 15, 20, 30];

export function DeviceDetailPage({ targetId }: { readonly targetId: string }) {
  const { api } = useApi();
  const onLink = useLinkHandler();
  const { selected, targets, updated } = useScreens();
  const apps = useResource<AppInfo[]>(() => api.apps(), "apps");
  const automation = useResource<Automation>(() => api.automation(), "automation");
  const data = selected?.kind === "browser" ? undefined : selected;
  const [lastInput, setLastInput] = useState<{ id: string; text: string } | null>(null);
  const [settingsMessage, setSettingsMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    document.title = `${data?.name ?? "Device"} · PixelHub`;
  }, [data?.name]);

  if (!data) {
    return <Loading />;
  }

  const sendGesture = (event: OperatorEvent) => {
    if (data.id !== targetId) return;
    api.targetInput(targetId, [event]).then(
      ({ results }) => { setLastInput({ id: data.id, text: results.join(", ") || "Ignored" }); },
      () => { setLastInput({ id: data.id, text: "Input could not be sent" }); },
    );
  };

  return (
    <>
      <a href="/devices" onClick={onLink} className="-mt-2 mb-1 inline-flex min-h-10 items-center gap-2 font-mono text-[11px] uppercase tracking-[0.14em] text-ink-dim hover:text-ink">
        <span aria-hidden="true">←</span> All displays
      </a>
      <PageHeader kicker={`${technologyLabel(data.technology)} · ${data.kind}`} title={data.name}>
        {data.kind === "device" && <DeviceLamp status={data.status} />}
        <div className="flex flex-wrap gap-2 text-xs sm:text-sm [&_a]:inline-flex [&_a]:min-h-10 [&_a]:items-center [&_a]:justify-center [&_a]:rounded-xs [&_a]:border [&_a]:px-2 sm:[&_a]:px-3">
          <a href={`/automation?screen=${data.id}`} onClick={onLink} aria-label="Weekly schedule" className="border-amber-dim bg-amber/10 text-amber hover:border-amber">
            <span className="hidden sm:inline">Weekly&nbsp;</span>Schedule
          </a>
          {data.kind !== "main" && (
            <a href="#app-settings" className="border-hairline bg-panel-800 text-ink hover:border-hairline-strong">App settings</a>
          )}
          <a
            href={data.kind === "main" ? "/display/matrix" : emulatorPath(data.id)}
            target="_blank"
            rel="noreferrer"
            aria-label="Preview in browser ↗"
            className="border-hairline bg-panel-800 text-ink hover:border-hairline-strong"
          >
            Preview<span className="hidden sm:inline">&nbsp;in browser</span>&nbsp;↗
          </a>
        </div>
      </PageHeader>
      <div className="grid gap-4 lg:grid-cols-12 lg:gap-5">
        <div className="flex min-w-0 flex-col gap-4 lg:col-span-7 lg:gap-5">
          <Panel title="Live preview" bodyClassName="p-0" aside={<span className="font-mono text-[10.5px] uppercase tracking-[0.14em] text-ink-faint">{data.effective.render_profile} profile</span>}>
            {data.kind === "main" ? (
              <MatrixPreview label={data.name} />
            ) : (
              <DevicePreview
                target={data.id}
                label={data.name}
                options={data.capabilities.touch && data.settings.accept_input ? { onGesture: sendGesture } : {}}
                footer={<PreviewControls target={data} send={sendGesture} result={lastInput?.id === data.id ? lastInput.text : ""} />}
              />
            )}
          </Panel>
          {data.kind === "main" ? (
            <MainSettings target={data} onSaved={updated} />
          ) : (
            <SettingsForm
              key={data.id}
              target={data}
              apps={apps.resource.data ?? []}
              automation={automation.resource.data}
              onSaved={updated}
              message={settingsMessage}
              setMessage={setSettingsMessage}
            />
          )}
          {data.kind !== "main" && apps.resource.data && (
            <TargetAppSettings target={data} apps={apps.resource.data} onSaved={targets.reload} />
          )}
        </div>
        <div className="flex min-w-0 flex-col gap-4 lg:col-span-5 lg:gap-5">
          <ActionsPanel target={data} onChanged={targets.reload} />
          <InfoPanel target={data} />
          {data.kind === "device" && <DiagnosticsPanel targetId={data.id} />}
        </div>
      </div>
    </>
  );
}

function MainSettings({ target, onSaved }: { readonly target: DisplayTarget; readonly onSaved: (t: DisplayTarget) => void }) {
  const { api } = useApi();
  const onLink = useLinkHandler();
  const [name, setName] = useState(target.name);
  const [group, setGroup] = useState(target.group);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  useUnsavedChanges(name !== target.name || group !== target.group);
  const save = (event: SyntheticEvent) => {
    event.preventDefault();
    api.putTarget(target.id, { name: name.trim(), group: group.trim() }).then(
      (saved) => {
        onSaved(saved);
        setMessage({ tone: "ok", text: "Saved." });
      },
      (e: unknown) => {
        setMessage({ tone: "error", text: e instanceof Error ? e.message : String(e) });
      },
    );
  };
  return (
    <Panel title="Main display">
      <form onSubmit={save} className="flex flex-col gap-3" noValidate>
        <p className="text-sm leading-relaxed text-ink-dim">
          The scheduler drives this display; the LED panel and every <code className="font-mono">/display/matrix</code> page show it. Size, rotation and brightness are in{" "}
          <a href="/displays" onClick={onLink} className="text-amber hover:underline">Displays</a>, what it shows in{" "}
          <a href={`/automation?screen=${target.id}`} onClick={onLink} className="text-amber hover:underline">Automation</a>.
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name" htmlFor="main-name">
            <TextInput id="main-name" value={name} maxLength={64} onChange={(e) => { setName(e.target.value); }} />
          </Field>
          <Field label="Group" htmlFor="main-group">
            <TextInput id="main-group" value={group} maxLength={40} onChange={(e) => { setGroup(e.target.value); }} />
          </Field>
        </div>
        {message && <Notice tone={message.tone}>{message.text}</Notice>}
        <div>
          <Button type="submit" variant="primary" disabled={!name.trim()}>Save</Button>
        </div>
      </form>
    </Panel>
  );
}

function SettingsForm({
  target,
  apps,
  automation,
  onSaved,
  message,
  setMessage,
}: {
  readonly target: DisplayTarget;
  readonly apps: readonly AppInfo[];
  readonly automation: Automation | null;
  readonly onSaved: (t: DisplayTarget) => void;
  readonly message: { tone: "ok" | "error"; text: string } | null;
  readonly setMessage: (message: { tone: "ok" | "error"; text: string } | null) => void;
}) {
  const { api } = useApi();
  const onLink = useLinkHandler();
  const [baseline, setBaseline] = useState(target);
  const caps = target.capabilities;
  const [name, setName] = useState(target.name);
  const [group, setGroup] = useState(target.group);
  const [settings, setSettings] = useState<TargetSettings>(target.settings);
  const [assignment, setAssignment] = useState<Assignment>(target.assignment.kind === "schedule" ? { kind: "main" } : target.assignment);
  const [busy, setBusy] = useState(false);
  const playlists = automation?.settings.playlists ?? [];
  const assignmentChanged = JSON.stringify(assignment) !== JSON.stringify(baseline.assignment);
  const settingsChanged = JSON.stringify(settings) !== JSON.stringify(baseline.settings);
  const dirty = name !== baseline.name || group !== baseline.group || assignmentChanged || settingsChanged;
  useUnsavedChanges(dirty);
  const stale = target.name !== baseline.name || target.group !== baseline.group || JSON.stringify(target.settings) !== JSON.stringify(baseline.settings) || JSON.stringify(target.assignment) !== JSON.stringify(baseline.assignment);
  const reset = () => {
    setBaseline(target);
    setName(target.name);
    setGroup(target.group);
    setSettings(target.settings);
    if (target.assignment.kind !== "schedule") setAssignment(target.assignment);
  };
  const recommended = new Set(target.recommended);
  const pull = target.effective.mode === "pull";
  const patch = (next: Partial<TargetSettings>) => {
    setSettings((s) => ({ ...s, ...next }));
  };

  const save = (event: SyntheticEvent) => {
    event.preventDefault();
    if (stale) return;
    if (assignmentChanged && baseline.assignment.kind === "weekly" && !window.confirm("Replace the weekly schedule and remove its saved rules?")) return;
    setBusy(true);
    api.putTarget(target.id, {
      ...(name !== baseline.name && { name: name.trim() }),
      ...(group !== baseline.group && { group: group.trim() }),
      ...(settingsChanged && { settings }),
      ...(assignmentChanged && baseline.assignment.kind !== "schedule" && { assignment, expected_assignment: baseline.assignment }),
    }).then(
      (saved) => {
        setBusy(false);
        setBaseline(saved);
        setName(saved.name);
        setGroup(saved.group);
        onSaved(saved);
        setMessage({ tone: "ok", text: "Saved and applied." });
      },
      (e: unknown) => {
        setBusy(false);
        setMessage({ tone: "error", text: e instanceof Error ? e.message : String(e) });
      },
    );
  };

  return (
    <Panel title="This display’s settings">
      <form onSubmit={save} noValidate className="flex flex-col gap-4">
        {stale && <Notice tone="warn">This screen changed in another session. <Button type="button" onClick={reset}>Load latest settings</Button></Notice>}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name" htmlFor="t-name">
            <TextInput id="t-name" value={name} maxLength={64} onChange={(e) => { setName(e.target.value); }} />
          </Field>
          <Field label="Group" htmlFor="t-group">
            <TextInput id="t-group" value={group} maxLength={40} placeholder="Optional" onChange={(e) => { setGroup(e.target.value); }} />
          </Field>
        </div>

        <div className="flex flex-col gap-2">
          <p className="font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">Content for this display</p>
          <p className="text-xs text-ink-faint">These choices apply only to {target.name}. <a href={`/automation?screen=${target.id}`} onClick={onLink} className="text-amber hover:underline">{assignment.kind === "weekly" ? "Edit weekly schedule" : "Set up a weekly schedule"}</a>.</p>
          <div role="group" aria-label="Shows" className="flex flex-wrap gap-1">
            <PanelButton pressed={assignment.kind === "main"} onClick={() => { setAssignment({ kind: "main" }); }}>Follow main schedule</PanelButton>
            <PanelButton pressed={assignment.kind === "app"} onClick={() => { setAssignment({ kind: "app", app: target.app ?? apps[0]?.id ?? "clock" }); }}>Single app</PanelButton>
            <PanelButton pressed={assignment.kind === "playlist"} disabled={playlists.length === 0} onClick={() => { setAssignment({ kind: "playlist", playlist: playlists[0]?.id ?? "" }); }}>Rotate a playlist</PanelButton>
          </div>
          {assignment.kind === "app" && (
            <Select aria-label="App" value={assignment.app} onChange={(e) => { setAssignment({ kind: "app", app: e.target.value }); }}>
              {!apps.some((a) => a.id === assignment.app) && <option value={assignment.app}>{assignment.app} (not installed)</option>}
              {apps.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.manifest.name}{!a.enabled ? " (disabled)" : ""}
                  {recommended.has(a.id) ? " · recommended" : ""}
                </option>
              ))}
            </Select>
          )}
          {assignment.kind === "playlist" && (
            <Select aria-label="Playlist" value={assignment.playlist} onChange={(e) => { setAssignment({ kind: "playlist", playlist: e.target.value }); }}>
              {!playlists.some((p) => p.id === assignment.playlist) && <option value={assignment.playlist}>{assignment.playlist} (missing)</option>}
              {playlists.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          )}
          <p className="text-xs leading-relaxed text-ink-faint">
            {assignment.kind === "weekly" ? "Weekly schedule active. Choose another mode and save to replace it."
              : assignment.kind === "main"
              ? "Shows whatever the main display's schedule shows, drawn for this display."
              : assignment.kind === "playlist"
                ? "Steps through the playlist automatically. Next and Previous skip between items."
                : "Recommended apps have a layout made for this kind of display; others show their LED layout scaled up."}
          </p>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Mounting" htmlFor="t-orientation" hint="Clockwise. Frames are turned on the server.">
            <Select id="t-orientation" value={settings.orientation} onChange={(e) => { patch({ orientation: Number(e.target.value) as TargetSettings["orientation"] }); }}>
              {caps.orientations.map((o) => <option key={o} value={o}>{o}°</option>)}
            </Select>
          </Field>
          {pull ? (
            <Field label="Refresh interval" htmlFor="t-refresh" hint="Longest sleep between wakes; sooner when the app's frame changes.">
              <Select id="t-refresh" value={settings.refresh_interval_s} onChange={(e) => { patch({ refresh_interval_s: Number(e.target.value) }); }}>
                {[...new Set([...REFRESH_CHOICES, settings.refresh_interval_s])].sort((a, b) => a - b).map((s) => (
                  <option key={s} value={s}>{formatDuration(s)}</option>
                ))}
              </Select>
            </Field>
          ) : (
            <Field label="Frame-rate cap" htmlFor="t-fps">
              <Select id="t-fps" value={settings.max_frame_rate ?? ""} onChange={(e) => { patch({ max_frame_rate: e.target.value ? Number(e.target.value) : null }); }}>
                <option value="">Auto (10 fps)</option>
                {FRAME_RATES.filter((r) => r <= caps.max_frame_rate).map((r) => <option key={r} value={r}>{r} fps</option>)}
              </Select>
            </Field>
          )}
        </div>

        {caps.colour === "rgb" && caps.technology !== "eink" && (
          <PanelThemePicker value={settings.theme ?? null} onChange={(theme) => { patch({ theme }); }} />
        )}
        {caps.brightness_control && (
          <div className="flex flex-col gap-2">
            <div className="flex items-center justify-between gap-3">
              <span className="font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">Brightness</span>
              <PanelButton pressed={settings.brightness === null} onClick={() => { patch({ brightness: settings.brightness === null ? (target.effective.brightness ?? 100) : null }); }}>
                Follow main
              </PanelButton>
            </div>
            {settings.brightness !== null && (
              <input
                type="range"
                min={0}
                max={100}
                value={settings.brightness}
                aria-label="Brightness"
                onChange={(e) => { patch({ brightness: Number(e.target.value) }); }}
                className="h-10 w-full cursor-pointer accent-amber"
              />
            )}
            <p className="text-xs text-ink-faint">{settings.brightness === null ? "Follows the main display's brightness schedule and night mode." : `${settings.brightness}%`}</p>
          </div>
        )}

        <InputControls capabilities={caps} settings={settings} patch={patch} />
        <details className="border-t border-hairline pt-3">
          <summary className="cursor-pointer font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">Advanced</summary>
          <div className="mt-3 grid gap-3 sm:grid-cols-3">
            <Field label="Pixel format" htmlFor="t-format">
              <Select id="t-format" value={settings.pixel_format} onChange={(e) => { patch({ pixel_format: e.target.value as TargetSettings["pixel_format"] }); }}>
                <option value="auto">Auto ({caps.pixel_formats[0]})</option>
                {caps.pixel_formats.map((f) => <option key={f} value={f}>{f}</option>)}
              </Select>
            </Field>
            <Field label="Compression" htmlFor="t-compression">
              <Select id="t-compression" value={settings.compression} onChange={(e) => { patch({ compression: e.target.value as TargetSettings["compression"] }); }}>
                <option value="auto">Auto</option>
                {caps.compression.map((c) => <option key={c} value={c}>{c}</option>)}
              </Select>
            </Field>
            <Field label="Transport" htmlFor="t-transport">
              <Select id="t-transport" value={settings.transport} onChange={(e) => { patch({ transport: e.target.value as TargetSettings["transport"] }); }}>
                <option value="auto">Auto ({caps.transport.modes[0]})</option>
                {caps.transport.modes.map((m) => <option key={m} value={m}>{m}</option>)}
              </Select>
            </Field>
          </div>
          <div className="mt-3 flex flex-wrap gap-x-6 gap-y-3">
            {caps.colour !== "rgb" && (
              <label className="flex items-center gap-2 text-sm text-ink-dim">
                <Toggle checked={settings.dither} label="Dither LED layouts" onChange={(next) => { patch({ dither: next }); }} />
                Dither scaled LED layouts
              </label>
            )}
          </div>
        </details>

        {message && <Notice tone={message.tone}>{message.text}</Notice>}
        <div>
          <Button type="submit" variant="primary" busy={busy} disabled={!name.trim() || stale || !dirty}>
            Save settings
          </Button>
        </div>
      </form>
    </Panel>
  );
}

function ActionsPanel({ target, onChanged }: { readonly target: DisplayTarget; readonly onChanged: () => void }) {
  const { api } = useApi();
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const paired = target.kind === "device" && target.status !== "revoked";
  const report = (text: string) => () => {
    setMessage({ tone: "ok", text });
    onChanged();
  };
  const fail = (e: unknown) => {
    setMessage({ tone: "error", text: e instanceof Error ? e.message : String(e) });
  };
  return (
    <Panel title="Actions">
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => { api.targetTestPattern(target.id, 30).then(report("Test pattern for 30 s, then back."), fail); }}>Test pattern</Button>
        {paired && (
          <>
            <Button onClick={() => { api.targetCommand(target.id, "identify", { duration_s: 10, pattern: "flash" }).then(report("Identify sent; a sleeping display gets it on its next wake."), fail); }}>Identify</Button>
            <Button onClick={() => { api.targetCommand(target.id, "restart").then(report("Restart sent."), fail); }}>Restart</Button>
            <Button
              variant="danger"
              onClick={() => {
                if (window.confirm(`Revoke ${target.name}? It must pair again to show anything.`)) api.revokeTarget(target.id).then(report("Revoked: its token no longer works."), fail);
              }}
            >
              Revoke
            </Button>
          </>
        )}
        {target.kind !== "main" && (
          <Button
            variant="danger"
            onClick={() => {
              if (window.confirm(`Remove ${target.name} and its saved settings?${target.kind === "device" ? " This also revokes its pairing; pair it again to reconnect." : " Its virtual preview will stop working."}`))
                api.deleteTarget(target.id).then(() => {
                  navigate("/devices");
                }, fail);
            }}
          >
            Remove
          </Button>
        )}
      </div>
      {message && <Notice tone={message.tone} className="mt-3">{message.text}</Notice>}
    </Panel>
  );
}

function InfoPanel({ target }: { readonly target: DisplayTarget }) {
  const now = useNow(5000);
  const t = target.telemetry;
  const e = target.effective;
  const ago = (iso: string | null) => (iso ? `${formatAge(now - new Date(iso).getTime())} ago` : "—");
  return (
    <Panel title="Display" bodyClassName="p-0">
      <dl className="grid grid-cols-2 gap-px bg-hairline">
        <Readout label="Resolution" value={resolutionLabel(target)} />
        <Readout label="Renders" value={`${e.logical_width}×${e.logical_height}`} tone="amber" />
        <Readout label="Format" value={e.pixel_format} />
        <Readout label="Compression" value={e.compression} />
        <Readout label="Mode" value={e.mode} />
        <Readout label="Model" value={target.model} />
        {target.kind === "device" && (
          <>
            <Readout label="Firmware" value={t.firmware_version ?? "—"} />
            <Readout label="Last seen" value={ago(t.last_seen)} />
            <Readout label="Address" value={t.address ?? "—"} />
            <Readout label="Wi-Fi" value={t.rssi_dbm === null ? "—" : `${t.rssi_dbm} dBm`} />
            <Readout label="Battery" value={t.battery_pct === null ? "—" : `${t.battery_pct}%`} />
            <Readout label="Frames sent" value={t.frames_sent} />
            <Readout label="Last frame" value={ago(t.last_frame_at)} />
            <Readout label="Next check-in" value={t.next_check_in ? formatClock(t.next_check_in) : "—"} />
            <Readout label="Paired" value={t.paired_at ? formatClock(t.paired_at) : "—"} />
            <Readout label="Token from" value={t.collected_from ?? "—"} />
          </>
        )}
      </dl>
    </Panel>
  );
}

function DiagnosticsPanel({ targetId }: { readonly targetId: string }) {
  const { api } = useApi();
  const diagnostics = useResource<TargetDiagnostics>(() => api.targetDiagnostics(targetId), `diag-${targetId}`, 10000);
  const data = diagnostics.resource.data;
  return (
    <Panel title="Diagnostics" bodyClassName="p-0">
      {!data ? (
        <div className="px-4"><Loading /></div>
      ) : (
        <div className="flex flex-col">
          <p className="label-engraved px-4 pt-3">Status reports</p>
          {data.statuses.length === 0 ? (
            <p className="px-4 py-2 text-sm text-ink-faint">No status report yet.</p>
          ) : (
            <ul className="max-h-48 overflow-auto px-4 py-2 font-mono text-[11px] text-ink-dim">
              {data.statuses.map((s) => (
                <li key={s.at} className="truncate">
                  <span className="text-ink-faint">{formatClock(s.at)}</span> {s.report.wake_reason} · up {formatDuration(s.report.uptime_s)} · heap{" "}
                  {s.report.free_heap_bytes ?? "--"} · rssi {s.report.rssi_dbm ?? "--"}
                  {s.report.frame_id_shown !== null && ` · frame ${s.report.frame_id_shown}`}
                </li>
              ))}
            </ul>
          )}
          <p className="label-engraved border-t border-hairline px-4 pt-3">Log</p>
          <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-all px-4 py-2 font-mono text-[11px] leading-relaxed text-ink-dim">
            {data.log.length > 0 ? data.log.join("\n") : "Nothing logged yet."}
          </pre>
        </div>
      )}
    </Panel>
  );
}
