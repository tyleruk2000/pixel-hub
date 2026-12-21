/** The Displays page's LED panel (HUB75) section: driver status, layout, wiring, timing, colour. */

import { useUnsavedChanges } from "../hooks/useUnsavedChanges";
import { useState, type ChangeEvent, type ReactNode, type SyntheticEvent } from "react";
import type { PanelSettings, PanelStatus, PanelType, RgbSequence } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useResource } from "../hooks/useResource";
import { applyPreset, DRIVER_LABEL, driverTone, MAPPINGS, matchingPreset, panelError, panelSize, PRESETS, restartSummary, ROW_ADDRESS_TYPES } from "../lib/panel";
import { PanelButton } from "./panel";
import { Button, Field, Loading, Notice, Panel, Select, StatusTag, TextInput, Toggle } from "./ui";

const PANEL_COLS = [32, 64, 128];
const PANEL_ROWS = [16, 32, 64];
const SEQUENCES: readonly RgbSequence[] = ["RGB", "RBG", "GRB", "GBR", "BRG", "BGR"];
const PANEL_TYPES: readonly { value: PanelType; label: string }[] = [
  { value: "", label: "Standard (no init sequence)" },
  { value: "FM6126A", label: "FM6126A" },
  { value: "FM6127", label: "FM6127" },
];

const num = (e: ChangeEvent<HTMLInputElement | HTMLSelectElement>) => (e.target.value.trim() === "" ? Number.NaN : Number(e.target.value));

export function LedPanelSettings({
  saved,
  display,
  onSaved,
}: {
  readonly saved: PanelSettings;
  readonly display: { width: number; height: number };
  readonly onSaved: (s: PanelSettings) => void;
}) {
  const { api } = useApi();
  const status = useResource<PanelStatus>(() => api.panelStatus(), "panel-status", 5000);
  const [note, setNote] = useState<string | null>(null);
  const current = status.resource.data;

  return (
    <Panel title="LED panel · HUB75" id="led-panel" aside={current && <StatusTag status={driverTone(current.state)}>{DRIVER_LABEL[current.state]}</StatusTag>}>
      <div className="flex flex-col gap-4">
        {current ? <DriverStatus status={current} /> : status.resource.error ? <Notice tone="error">{status.resource.error.message}</Notice> : <Loading />}
        <PanelForm
          key={JSON.stringify(saved)}
          saved={saved}
          display={display}
          onEdit={() => { setNote(null); }}
          onSaved={(next) => {
            status.reload();
            onSaved(next);
            setNote("Saved. Live settings are applied; check the status above for anything that needs a restart.");
          }}
        />
        {note && <Notice tone="ok">{note}</Notice>}
        <p className="border-t border-hairline pt-3 text-xs leading-relaxed text-ink-faint">
          The driver starts once, while PixelHub starts as root; PixelHub then switches to its own unprivileged user and cannot start
          the driver again. So brightness, rotation, colour and on/off apply at once, and the other options after a restart.
        </p>
      </div>
    </Panel>
  );
}

function DriverStatus({ status }: { readonly status: PanelStatus }) {
  const { api } = useApi();
  const [restart, setRestart] = useState<{ tone: "info" | "error"; text: string } | null>(null);
  const tone = status.state === "error" || status.state === "not_installed" ? "error" : "info";

  const restartNow = () => {
    api.restart().then(
      () => {
        setRestart({ tone: "info", text: "Restarting… this page reconnects when PixelHub is back." });
      },
      (e: unknown) => {
        setRestart({ tone: "error", text: e instanceof Error ? e.message : String(e) });
      },
    );
  };

  return (
    <>
      <dl className="grid grid-cols-2 gap-px bg-hairline font-mono text-sm sm:grid-cols-4">
        <Cell label="Driver">{DRIVER_LABEL[status.state]}</Cell>
        <Cell label="Library">{status.library_version ?? "—"}</Cell>
        <Cell label="Runs as">{status.running_as}</Cell>
        <Cell label="Frames">{status.frames_shown.toLocaleString()}</Cell>
      </dl>
      {status.message && <Notice tone={tone}>{status.message}</Notice>}
      {status.restart_required && (
        <Notice tone="warn">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span>
              Restart required to apply: <strong className="font-medium">{restartSummary(status.restart_reasons)}</strong>.
            </span>
            <Button size="sm" variant="primary" onClick={restartNow}>
              Restart PixelHub
            </Button>
          </div>
        </Notice>
      )}
      {restart && <Notice tone={restart.tone}>{restart.text}</Notice>}
    </>
  );
}

function Cell({ label, children }: { readonly label: string; readonly children: ReactNode }) {
  return (
    <div className="min-w-0 bg-panel-950 px-3 py-2">
      <dt className="label-engraved">{label}</dt>
      <dd className="mt-1 truncate tabular-nums text-ink">{children}</dd>
    </div>
  );
}

function Section({ title, tag, children }: { readonly title: string; readonly tag?: string; readonly children: ReactNode }) {
  return (
    <fieldset className="flex min-w-0 flex-col gap-3 border-t border-hairline pt-4">
      <legend className="float-left mb-3 flex w-full items-baseline justify-between gap-2">
        <span className="label-engraved">{title}</span>
        {tag && <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-ink-faint">{tag}</span>}
      </legend>
      {children}
    </fieldset>
  );
}

function PanelForm({
  saved,
  display,
  onEdit,
  onSaved,
}: {
  readonly saved: PanelSettings;
  readonly display: { width: number; height: number };
  readonly onEdit: () => void;
  readonly onSaved: (s: PanelSettings) => void;
}) {
  const { api } = useApi();
  const [draft, setDraft] = useState(saved);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const update = (change: (d: PanelSettings) => PanelSettings) => {
    setDraft(change);
    setError(null);
    onEdit();
  };
  const set = <K extends keyof PanelSettings>(key: K, value: PanelSettings[K]) => {
    update((d) => ({ ...d, [key]: value }));
  };
  const setColour = (key: keyof PanelSettings["colour"], value: number) => {
    update((d) => ({ ...d, colour: { ...d.colour, [key]: value } }));
  };

  const invalid = panelError(draft);
  const size = panelSize(draft);
  const preset = matchingPreset(draft);
  const unchanged = JSON.stringify(draft) === JSON.stringify(saved);
  useUnsavedChanges(!unchanged);
  const resizes = draft.enabled && (size.width !== display.width || size.height !== display.height);

  const save = (event: SyntheticEvent) => {
    event.preventDefault();
    if (invalid) return;
    setBusy(true);
    api.putPanel(draft).then(
      (next) => {
        setBusy(false);
        onSaved(next);
      },
      (e: unknown) => {
        setBusy(false);
        setError(e instanceof Error ? e.message : String(e));
      },
    );
  };

  return (
    <form onSubmit={save} noValidate className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm text-ink">Drive a HUB75 panel from this machine</p>
          <p className="text-xs text-ink-faint">Off: the browser emulator is the only display.</p>
        </div>
        <Toggle id="panel-enabled" label="LED panel output" checked={draft.enabled} onChange={(v) => { set("enabled", v); }} />
      </div>

      <Section title="Preset">
        <div className="flex flex-col gap-1.5" role="group" aria-label="Presets">
          {PRESETS.map((p) => (
            <PanelButton key={p.id} pressed={preset?.id === p.id} className="h-auto min-h-10 justify-start py-2 text-left normal-case tracking-normal" onClick={() => { update((d) => applyPreset(d, p)); }}>
              <span className="flex min-w-0 flex-col gap-0.5">
                <span className="font-mono text-[11px] uppercase tracking-[0.12em]">{p.label}</span>
                <span className="font-sans text-xs normal-case tracking-normal text-ink-faint">{p.detail}</span>
              </span>
            </PanelButton>
          ))}
        </div>
      </Section>

      <Section title="Layout" tag="Applied at start">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Field label="Panel width" htmlFor="panel-cols">
            <Select id="panel-cols" value={draft.cols} onChange={(e) => { set("cols", num(e)); }}>
              {(PANEL_COLS.includes(draft.cols) ? PANEL_COLS : [draft.cols, ...PANEL_COLS]).map((c) => <option key={c} value={c}>{c} px</option>)}
            </Select>
          </Field>
          <Field label="Panel height" htmlFor="panel-rows">
            <Select id="panel-rows" value={draft.rows} onChange={(e) => { set("rows", num(e)); }}>
              {(PANEL_ROWS.includes(draft.rows) ? PANEL_ROWS : [draft.rows, ...PANEL_ROWS]).map((r) => <option key={r} value={r}>{r} px</option>)}
            </Select>
          </Field>
          <Field label="Chained" htmlFor="panel-chain" hint="Side by side">
            <TextInput id="panel-chain" inputMode="numeric" value={Number.isNaN(draft.chain_length) ? "" : draft.chain_length} onChange={(e) => { set("chain_length", num(e)); }} />
          </Field>
          <Field label="Parallel" htmlFor="panel-parallel" hint="Stacked chains">
            <Select id="panel-parallel" value={draft.parallel} onChange={(e) => { set("parallel", num(e)); }}>
              {[1, 2, 3].map((p) => <option key={p} value={p}>{p}</option>)}
            </Select>
          </Field>
        </div>
        <dl className="grid grid-cols-2 gap-px bg-hairline font-mono text-sm">
          <Cell label="Panel total">{invalid ? "—" : `${size.width}×${size.height}`}</Cell>
          <Cell label="Display now">{`${display.width}×${display.height}`}</Cell>
        </dl>
        {resizes && !invalid && <p className="text-xs text-amber">Saving with the output on sets the display to {size.width}×{size.height}.</p>}
      </Section>

      <Section title="Wiring and timing" tag="Applied at start">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Hardware mapping" htmlFor="panel-mapping" hint={draft.hardware_mapping === "regular" ? "Direct GPIO wiring; up to 3 parallel chains." : "One chain. The flicker mod needs a GPIO4–GPIO18 bridge."}>
            <Select id="panel-mapping" value={draft.hardware_mapping} onChange={(e) => { set("hardware_mapping", e.target.value as PanelSettings["hardware_mapping"]); }}>
              {MAPPINGS.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
            </Select>
          </Field>
          <Field label="GPIO slowdown" htmlFor="panel-slowdown" hint="Raise if the image is garbled (Pi 4: 3–4).">
            <Select id="panel-slowdown" value={draft.gpio_slowdown} onChange={(e) => { set("gpio_slowdown", num(e)); }}>
              {Array.from({ length: 11 }, (_, i) => <option key={i} value={i}>{i}</option>)}
            </Select>
          </Field>
          <Field label="Panel driver chip" htmlFor="panel-type" hint="Try FM6126A if the panel stays dark.">
            <Select id="panel-type" value={draft.panel_type} onChange={(e) => { set("panel_type", e.target.value as PanelType); }}>
              {PANEL_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </Select>
          </Field>
          <Field label="PWM bits" htmlFor="panel-pwm" hint="Fewer bits: fewer colours, faster refresh.">
            <Select id="panel-pwm" value={draft.pwm_bits} onChange={(e) => { set("pwm_bits", num(e)); }}>
              {Array.from({ length: 11 }, (_, i) => 11 - i).map((b) => <option key={b} value={b}>{b}</option>)}
            </Select>
          </Field>
        </div>
        <details className="group border border-hairline bg-panel-950">
          <summary className="cursor-pointer select-none px-3 py-2.5 font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim hover:text-ink">
            Advanced
          </summary>
          <div className="grid gap-3 border-t border-hairline p-3 sm:grid-cols-2">
            <Field label="Row addressing" htmlFor="panel-rowaddr">
              <Select id="panel-rowaddr" value={draft.row_address_type} onChange={(e) => { set("row_address_type", num(e)); }}>
                {ROW_ADDRESS_TYPES.map((label, i) => <option key={label} value={i}>{i} · {label}</option>)}
              </Select>
            </Field>
            <Field label="Multiplexing" htmlFor="panel-mux" hint="0 for most indoor panels.">
              <TextInput id="panel-mux" inputMode="numeric" value={Number.isNaN(draft.multiplexing) ? "" : draft.multiplexing} onChange={(e) => { set("multiplexing", num(e)); }} />
            </Field>
            <Field label="PWM LSB time" htmlFor="panel-lsb" hint="Nanoseconds, 50–3000. Higher: less ghosting.">
              <TextInput id="panel-lsb" inputMode="numeric" value={Number.isNaN(draft.pwm_lsb_nanoseconds) ? "" : draft.pwm_lsb_nanoseconds} onChange={(e) => { set("pwm_lsb_nanoseconds", num(e)); }} />
            </Field>
            <Field label="Colour order" htmlFor="panel-seq" hint="If red shows as blue or green.">
              <Select id="panel-seq" value={draft.led_rgb_sequence} onChange={(e) => { set("led_rgb_sequence", e.target.value as RgbSequence); }}>
                {SEQUENCES.map((s) => <option key={s} value={s}>{s}</option>)}
              </Select>
            </Field>
            <div className="flex items-center justify-between gap-3 sm:col-span-2">
              <div className="min-w-0">
                <p className="text-sm text-ink">Disable hardware pulsing</p>
                <p className="text-xs text-ink-faint">Works with on-board audio loaded and without root, but flickers more.</p>
              </div>
              <Toggle id="panel-nopulse" label="Disable hardware pulsing" checked={draft.disable_hardware_pulsing} onChange={(v) => { set("disable_hardware_pulsing", v); }} />
            </div>
          </div>
        </details>
      </Section>

      <Section title="Colour correction" tag="Live · panel only">
        <div className="grid gap-x-5 gap-y-2 sm:grid-cols-2">
          <Slider id="panel-red" label="Red" value={draft.colour.red} unit="%" onChange={(v) => { setColour("red", v); }} />
          <Slider id="panel-green" label="Green" value={draft.colour.green} unit="%" onChange={(v) => { setColour("green", v); }} />
          <Slider id="panel-blue" label="Blue" value={draft.colour.blue} unit="%" onChange={(v) => { setColour("blue", v); }} />
          <Slider id="panel-gamma" label="Extra gamma" value={draft.colour.gamma} min={0.5} max={3} step={0.05} format={(v) => v.toFixed(2)} onChange={(v) => { setColour("gamma", v); }} />
        </div>
        <p className="text-xs text-ink-faint">On top of the driver's own luminance correction; the browser emulator is not affected.</p>
      </Section>

      {invalid && <Notice tone="error">{invalid}</Notice>}
      {error && <Notice tone="error">{error}</Notice>}
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" variant="primary" busy={busy} disabled={invalid !== null || unchanged}>
          Save LED panel
        </Button>
        {!unchanged && (
          <Button variant="ghost" onClick={() => { update(() => saved); }}>
            Discard
          </Button>
        )}
      </div>
    </form>
  );
}

function Slider({
  id,
  label,
  value,
  onChange,
  min = 0,
  max = 100,
  step = 1,
  unit = "",
  format = String,
}: {
  readonly id: string;
  readonly label: string;
  readonly value: number;
  readonly onChange: (v: number) => void;
  readonly min?: number;
  readonly max?: number;
  readonly step?: number;
  readonly unit?: string;
  readonly format?: (v: number) => string;
}) {
  return (
    <div className="flex min-w-0 flex-col">
      <div className="flex items-baseline justify-between">
        <label htmlFor={id} className="font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">
          {label}
        </label>
        <output htmlFor={id} className="font-mono text-sm text-amber tabular-nums">
          {format(value)}
          {unit}
        </output>
      </div>
      <input id={id} type="range" min={min} max={max} step={step} value={value} onChange={(e) => { onChange(Number(e.target.value)); }} className="h-9 w-full cursor-pointer accent-amber" />
    </div>
  );
}
