import { PanelThemePicker } from "../components/PanelThemePicker";
import { useCallback, useEffect, useRef, useState, type SyntheticEvent } from "react";
import { ApiError } from "../api/client";
import type { AppInfo, Automation, DisplaySettings, PanelSettings, Rotation } from "../api/types";
import { LedPanelSettings } from "../components/LedPanelSettings";
import { MatrixPreview } from "../components/MatrixPreview";
import { PanelButton } from "../components/panel";
import { Button, CopyField, Field, Loading, Notice, PageHeader, Panel, Select, TextInput } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useUnsavedChanges } from "../hooks/useUnsavedChanges";
import { useNow } from "../hooks/useNow";
import { useResource } from "../hooks/useResource";
import { formatAge } from "../lib/format";
import { guessLayout, PANEL_SIZES, sizeError, totalSize } from "../lib/geometry";
import { DEFAULT_KIOSK, displayUrl, type KioskSpec } from "../lib/kiosk";

const ROTATIONS: readonly Rotation[] = [0, 90, 180, 270];

export function DisplaysPage() {
  const { api } = useApi();
  const settings = useResource<DisplaySettings>(() => api.displaySettings(), "display-settings");
  const panel = useResource<PanelSettings>(() => api.panel(), "panel-settings");
  const [previewBrightness, setPreviewBrightness] = useState<number | undefined>(undefined);

  useEffect(() => {
    document.title = "Main display · PixelHub";
  }, []);

  return (
    <>
      <PageHeader kicker="Shared output" title="Main display">
        <a href="/devices" className="text-sm text-amber hover:underline">All displays</a>
        <a href="/automation?screen=main" className="text-sm text-amber hover:underline">Edit main schedule</a>
      </PageHeader>
      <p className="mb-5 max-w-3xl text-sm leading-relaxed text-ink-dim">
        The shared output that other displays can follow. Set its brightness and matrix size here;
        choose apps and times in the main schedule. To configure a physical or virtual screen independently,
        open it in <a href="/devices" className="text-amber hover:underline">Devices</a>.
      </p>
      <div className="grid gap-4 lg:grid-cols-12 lg:gap-5">
        <div className="flex min-w-0 flex-col gap-4 lg:col-span-7 lg:gap-5">
          <Panel title="Main display · live" bodyClassName="p-0">
            <MatrixPreview label="Main display" {...(previewBrightness !== undefined && { brightness: previewBrightness })} />
          </Panel>
          {settings.resource.data ? (
            <>
              <BrightnessPanel settings={settings.resource.data} onSaved={settings.set} onPreview={setPreviewBrightness} />
              {panel.resource.data ? (
                <LedPanelSettings
                  saved={panel.resource.data}
                  display={settings.resource.data}
                  onSaved={(next) => {
                    panel.set(next);
                    settings.reload();
                  }}
                />
              ) : (
                panel.resource.error && <Notice tone="error">{panel.resource.error.message}</Notice>
              )}
            </>
          ) : settings.resource.error ? (
            <Notice tone="error">{settings.resource.error.message}</Notice>
          ) : (
            <Loading />
          )}
        </div>
        <div className="flex min-w-0 flex-col gap-4 lg:col-span-5 lg:gap-5">
          <DiagnosticsPanel />
          {settings.resource.data && (
            <GeometryPanel
              key={`${settings.resource.data.width}x${settings.resource.data.height}`}
              settings={settings.resource.data}
              onSaved={settings.set}
              lockedBy={panel.resource.data?.enabled ? panel.resource.data : null}
            />
          )}
          <LinksPanel />
        </div>
      </div>
    </>
  );
}

/** Sends the newest value; while a request is in flight, later values wait and only the last is sent. */
function useLatestSender<T>(send: (value: T) => Promise<unknown>): (value: T) => void {
  const sendRef = useRef(send);
  const queue = useRef<{ busy: boolean; pending: { value: T } | null }>({ busy: false, pending: null });
  useEffect(() => {
    sendRef.current = send;
  });
  return useCallback((value: T) => {
    const q = queue.current;
    q.pending = { value };
    const pump = () => {
      const next = q.pending;
      if (q.busy || !next) return;
      q.pending = null;
      q.busy = true;
      void sendRef.current(next.value).finally(() => {
        q.busy = false;
        pump();
      });
    };
    pump();
  }, []);
}

function BrightnessPanel({
  settings,
  onSaved,
  onPreview,
}: {
  readonly settings: DisplaySettings;
  readonly onSaved: (s: DisplaySettings) => void;
  readonly onPreview: (b: number | undefined) => void;
}) {
  const { api } = useApi();
  const [value, setValue] = useState(settings.brightness);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(settings);
  useEffect(() => {
    latest.current = settings;
  }, [settings]);
  const send = useLatestSender((brightness: number) =>
    api.putDisplaySettings({ ...latest.current, brightness }).then(
      (saved) => {
        setError(null);
        onSaved(saved);
        onPreview(undefined);
      },
      (e: unknown) => {
        setError(e instanceof Error ? e.message : String(e));
      },
    ),
  );

  return (
    <Panel title="Brightness" aside={<output htmlFor="brightness" className="font-mono text-sm text-amber tabular-nums">{value}%</output>}>
      <input
        id="brightness"
        type="range"
        min={0}
        max={100}
        step={1}
        value={value}
        aria-label="Display brightness"
        aria-valuetext={`${value} percent`}
        onChange={(e) => {
          const next = Number(e.target.value);
          setValue(next);
          onPreview(next);
          send(next);
        }}
        className="h-10 w-full cursor-pointer accent-amber"
      />
      <div className="mt-1 flex justify-between font-mono text-[10px] text-ink-faint">
        <span>0</span>
        <span>50</span>
        <span>100</span>
      </div>
      <p className="mt-2 text-xs text-ink-faint">Applied live to every connected display; adapters dim the output, apps do not change.</p>
      {error && <Notice tone="error" className="mt-3">{error}</Notice>}
    </Panel>
  );
}

function GeometryPanel({
  settings,
  onSaved,
  lockedBy,
}: {
  readonly settings: DisplaySettings;
  readonly onSaved: (s: DisplaySettings) => void;
  /** While the LED panel output is on, its layout sets the size. */
  readonly lockedBy: PanelSettings | null;
}) {
  const { api } = useApi();
  const initial = guessLayout(settings.width, settings.height);
  const standard = PANEL_SIZES.includes(initial.panelWidth) && PANEL_SIZES.includes(initial.panelHeight);
  const [mode, setMode] = useState<"panels" | "pixels">(standard ? "panels" : "pixels");
  const [panelWidth, setPanelWidth] = useState(standard ? initial.panelWidth : 64);
  const [panelHeight, setPanelHeight] = useState(standard ? initial.panelHeight : 64);
  const [chain, setChain] = useState(String(initial.chain));
  const [rows, setRows] = useState(String(initial.rows));
  const [width, setWidth] = useState(String(settings.width));
  const [height, setHeight] = useState(String(settings.height));
  const [theme, setTheme] = useState(settings.theme ?? "instrument");
  const [rotation, setRotation] = useState<Rotation>(settings.rotation);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const size =
    mode === "panels"
      ? totalSize({ panelWidth, panelHeight, chain: Number(chain), rows: Number(rows) })
      : { width: Number(width), height: Number(height) };
  const invalid = sizeError(size.width, size.height);
  const upright = rotation === 90 || rotation === 270 ? `${size.height}×${size.width}` : `${size.width}×${size.height}`;
  const unchanged = size.width === settings.width && size.height === settings.height && rotation === settings.rotation && theme === (settings.theme ?? "instrument");
  useUnsavedChanges(!unchanged);

  const save = (event: SyntheticEvent) => {
    event.preventDefault();
    if (invalid) return;
    setBusy(true);
    api.putDisplaySettings({ ...settings, width: size.width, height: size.height, rotation, theme }).then(
      (saved) => {
        setBusy(false);
        onSaved(saved);
        setMessage({ tone: "ok", text: "Display settings applied." });
      },
      (e: unknown) => {
        setBusy(false);
        setMessage({ tone: "error", text: e instanceof ApiError || e instanceof Error ? e.message : String(e) });
      },
    );
  };

  return (
    <Panel title="Matrix geometry">
      <form onSubmit={save} noValidate className="flex flex-col gap-4">
        {lockedBy ? (
          <Notice>
            The LED panel output is on, so the size follows its layout: {lockedBy.cols * lockedBy.chain_length}×{lockedBy.rows * lockedBy.parallel}. Change it in the LED panel section.
          </Notice>
        ) : (
          <>
            <div role="group" aria-label="Enter size as" className="flex gap-1">
              <PanelButton pressed={mode === "panels"} onClick={() => { setMode("panels"); }}>
                Panels
              </PanelButton>
              <PanelButton pressed={mode === "pixels"} onClick={() => { setMode("pixels"); }}>
                Pixels
              </PanelButton>
            </div>
            {mode === "panels" ? (
              <div className="grid grid-cols-2 gap-3">
                <Field label="Panel width" htmlFor="pw">
                  <Select id="pw" value={panelWidth} onChange={(e) => { setPanelWidth(Number(e.target.value)); }}>
                    {PANEL_SIZES.map((s) => <option key={s} value={s}>{s} px</option>)}
                  </Select>
                </Field>
                <Field label="Panel height" htmlFor="ph">
                  <Select id="ph" value={panelHeight} onChange={(e) => { setPanelHeight(Number(e.target.value)); }}>
                    {PANEL_SIZES.map((s) => <option key={s} value={s}>{s} px</option>)}
                  </Select>
                </Field>
                <Field label="Chained" htmlFor="chain" hint="Side by side">
                  <TextInput id="chain" inputMode="numeric" value={chain} onChange={(e) => { setChain(e.target.value); }} />
                </Field>
                <Field label="Rows" htmlFor="rows" hint="Stacked">
                  <TextInput id="rows" inputMode="numeric" value={rows} onChange={(e) => { setRows(e.target.value); }} />
                </Field>
              </div>
            ) : (
              <div className="grid grid-cols-2 gap-3">
                <Field label="Width" htmlFor="w">
                  <TextInput id="w" inputMode="numeric" value={width} onChange={(e) => { setWidth(e.target.value); }} />
                </Field>
                <Field label="Height" htmlFor="h">
                  <TextInput id="h" inputMode="numeric" value={height} onChange={(e) => { setHeight(e.target.value); }} />
                </Field>
              </div>
            )}
          </>
        )}
        <PanelThemePicker main value={theme} onChange={(next) => { setTheme(next ?? "instrument"); }} />
        <Field label="Mounting rotation" htmlFor="rotation" hint="Clockwise. Apps always render upright; the panel driver turns the image.">
          <Select id="rotation" value={rotation} onChange={(e) => { setRotation(Number(e.target.value) as Rotation); }}>
            {ROTATIONS.map((r) => <option key={r} value={r}>{r}°</option>)}
          </Select>
        </Field>
        <dl className="grid grid-cols-2 gap-px bg-hairline font-mono text-sm">
          <div className="bg-panel-950 px-3 py-2">
            <dt className="label-engraved">Panel total</dt>
            <dd className="mt-1 tabular-nums text-ink">{invalid ? "—" : `${size.width}×${size.height}`}</dd>
          </div>
          <div className="bg-panel-950 px-3 py-2">
            <dt className="label-engraved">Apps render at</dt>
            <dd className="mt-1 tabular-nums text-amber">{invalid ? "—" : upright}</dd>
          </div>
        </dl>
        {invalid && <Notice tone="error">{invalid}</Notice>}
        {message && <Notice tone={message.tone}>{message.text}</Notice>}
        <div>
          <Button type="submit" variant="primary" busy={busy} disabled={invalid !== null || unchanged}>
            {theme !== (settings.theme ?? "instrument") ? "Apply display settings" : "Apply geometry"}
          </Button>
        </div>
        {settings.rotation !== 0 && (
          <figure className="flex flex-col gap-2">
            <figcaption className="label-engraved">As sent to the rotated panel</figcaption>
            <img
              src={`/api/display/frame.png?orientation=panel&t=${settings.width}x${settings.height}r${settings.rotation}`}
              alt="Current frame in panel orientation"
              className="w-full max-w-sm border border-hairline bg-black"
              style={{ imageRendering: "pixelated" }}
            />
          </figure>
        )}
      </form>
    </Panel>
  );
}

function DiagnosticsPanel() {
  const { api } = useApi();
  const { resource, set, reload } = useResource<Automation>(() => api.automation(), "automation", 5000);
  const [duration, setDuration] = useState("30");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const now = useNow(1000);
  const override = resource.data?.status.override ?? null;
  const remaining = override ? new Date(override.until).getTime() - now : 0;

  useEffect(() => {
    if (override && remaining <= 0) reload();
  }, [override, remaining, reload]);

  const run = () => {
    setBusy(true);
    setError(null);
    api
      .startTestPattern(Number(duration))
      .then((status) => {
        if (resource.data) set({ ...resource.data, status });
      })
      .catch((e: unknown) => {
        setError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        setBusy(false);
      });
  };
  const stop = () => {
    api.stopTestPattern().then(reload, (e: unknown) => {
      setError(e instanceof Error ? e.message : String(e));
    });
  };

  return (
    <Panel title="Diagnostics">
      <p className="mb-3 text-sm leading-relaxed text-ink-dim">
        Shows the test pattern app (bars, grid, gradients — choose in its settings) for a while, then returns to what
        was showing.
      </p>
      {override && remaining > 0 ? (
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-2 font-mono text-sm text-amber tabular-nums">
            <span aria-hidden="true" className="size-1.5 animate-pulse bg-amber" />
            Test pattern · {formatAge(remaining)} left
          </span>
          <Button variant="danger" onClick={stop}>
            End now
          </Button>
        </div>
      ) : (
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Duration" htmlFor="tp-duration" className="w-36">
            <Select id="tp-duration" value={duration} onChange={(e) => { setDuration(e.target.value); }}>
              {[15, 30, 60, 120, 300].map((s) => <option key={s} value={s}>{s < 60 ? `${s} s` : `${s / 60} min`}</option>)}
            </Select>
          </Field>
          <Button variant="primary" onClick={run} busy={busy} disabled={!resource.data}>
            Run test pattern
          </Button>
        </div>
      )}
      {error && <Notice tone="error" className="mt-3">{error}</Notice>}
    </Panel>
  );
}

function LinksPanel() {
  const { api } = useApi();
  const apps = useResource<AppInfo[]>(() => api.apps(), "apps");
  const [spec, setSpec] = useState<KioskSpec>(DEFAULT_KIOSK);
  const origin = window.location.origin;
  const options = spec.options;
  const toggle = (key: "gap" | "glow" | "grid" | "controls") => {
    setSpec((s) => ({ ...s, options: { ...s.options, [key]: !s.options[key] } }));
  };

  return (
    <Panel title="Display pages">
      <div className="flex flex-col gap-4">
        <Field label="Main display" htmlFor="url-main" hint="Open on any screen to mirror the matrix.">
          <CopyField id="url-main" value={`${origin}/display/matrix`} label="main display URL" />
        </Field>
        <div className="flex flex-col gap-3 border-t border-hairline pt-4">
          <p className="label-engraved">Kiosk link builder</p>
          <Field label="Shows" htmlFor="kiosk-app">
            <Select
              id="kiosk-app"
              value={spec.app ?? ""}
              onChange={(e) => {
                setSpec((s) => ({ ...s, app: e.target.value || null }));
              }}
            >
              <option value="">The main display (follows rotation)</option>
              {(apps.resource.data ?? []).map((a) => <option key={a.id} value={a.id}>{a.manifest.name} only</option>)}
            </Select>
          </Field>
          <div className="flex flex-wrap gap-1">
            <PanelButton pressed={options.led === "round"} onClick={() => { setSpec((s) => ({ ...s, options: { ...s.options, led: s.options.led === "round" ? "square" : "round" } })); }}>
              Round LEDs
            </PanelButton>
            <PanelButton pressed={options.gap} onClick={() => { toggle("gap"); }}>Pitch</PanelButton>
            <PanelButton pressed={options.glow} onClick={() => { toggle("glow"); }}>Glow</PanelButton>
            <PanelButton pressed={options.grid} onClick={() => { toggle("grid"); }}>Grid</PanelButton>
            <PanelButton pressed={!options.controls} onClick={() => { toggle("controls"); }}>Hide controls</PanelButton>
          </div>
          <CopyField id="url-kiosk" value={displayUrl(origin, spec)} label="kiosk URL" />
          <a href={displayUrl(origin, spec)} target="_blank" rel="noreferrer" className="self-start font-mono text-[11px] uppercase tracking-[0.14em] text-amber hover:underline">
            Open in new tab ↗
          </a>
        </div>
      </div>
    </Panel>
  );
}
