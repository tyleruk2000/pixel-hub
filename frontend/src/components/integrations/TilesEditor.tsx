/** The dashboard tiles editor: pages of up to six tiles, each bound to a source, with a
 * live value preview per tile and presets for common energy and home setups. */

import { useUnsavedChanges } from "../../hooks/useUnsavedChanges";
import { useEffect, useMemo, useState } from "react";
import { ApiError } from "../../api/client";
import type { CustomSource, Preset, Preview, Tile, TileKind, TilesConfig } from "../../api/integrations";
import type { AppInfo } from "../../api/types";
import { useApi } from "../../hooks/useApi";
import {
  MAX_PAGES,
  MAX_TILES,
  TILE_KINDS,
  addPage,
  configProblems,
  move,
  newTile,
  removeAt,
  replaceAt,
  ringFraction,
  sourceLabel,
  tileProblems,
  toTilesConfig,
  errorText,
  updateTile,
} from "../../lib/integrations";
import { Button, Field, Notice, Panel, Select, TextInput } from "../ui";
import { SwitchRow } from "./common";
import { SourcePicker } from "./SourcePicker";

type Selection = { readonly page: number; readonly tile: number | null };

type Message = { readonly tone: "ok" | "error"; readonly text: string };

export function TilesEditor({
  app,
  onSaved,
  message,
  setMessage,
}: {
  readonly app: AppInfo;
  readonly onSaved: (app: AppInfo) => void;
  /** Held by the page, so "Saved" survives the editor re-mounting with the new config. */
  readonly message: Message | null;
  readonly setMessage: (message: Message | null) => void;
}) {
  const { api } = useApi();
  const saved = useMemo(() => toTilesConfig(app.config), [app.config]);
  const [config, setConfig] = useState<TilesConfig>(saved);
  const [selection, setSelection] = useState<Selection>({ page: 0, tile: null });
  const [sources, setSources] = useState<readonly CustomSource[]>([]);
  const [topics, setTopics] = useState<readonly string[]>([]);
  const [presets, setPresets] = useState<readonly Preset[]>([]);
  const [saving, setSaving] = useState(false);
  const dirty = JSON.stringify(config) !== JSON.stringify(saved);
  useUnsavedChanges(dirty);
  const problems = configProblems(config);
  const page = config.pages[selection.page];

  useEffect(() => {
    api.sources().then((s) => { setSources(s.sources.sources); }, () => undefined);
    api.presets().then(setPresets, () => undefined);
    api.inspector().then((i) => { setTopics(i.messages.map((m) => m.topic)); }, () => undefined);
  }, [api]);

  const edit = (next: TilesConfig) => {
    setConfig(next);
    setMessage(null);
  };

  const save = () => {
    if (problems > 0) {
      setMessage({ tone: "error", text: "Fix the marked tiles first." });
      return;
    }
    setSaving(true);
    api
      .putAppConfig(app.id, config as unknown as Parameters<typeof api.putAppConfig>[1])
      .then((updated) => {
        onSaved(updated);
        setMessage({ tone: "ok", text: "Saved and applied." });
      })
      .catch((e: unknown) => {
        const detail = e instanceof ApiError && Object.keys(e.fieldErrors).length ? ` ${Object.entries(e.fieldErrors).slice(0, 2).map(([k, v]) => `${k}: ${v}`).join("; ")}` : "";
        setMessage({ tone: "error", text: `${errorText(e)}${detail}` });
      })
      .finally(() => {
        setSaving(false);
      });
  };

  const addPreset = (id: string) => {
    const preset = presets.find((p) => p.id === id);
    if (!preset || config.pages.length >= MAX_PAGES) return;
    const next = addPage(config, toTilesConfig({ pages: [preset.page] }).pages[0] ?? preset.page);
    edit(next);
    setSelection({ page: next.pages.length - 1, tile: null });
  };

  const addTile = () => {
    if (!page || page.tiles.length >= MAX_TILES) return;
    const first = sources[0];
    const tile = newTile(first ? { kind: "custom", source: first.id } : { kind: "mqtt", topic: "" }, `Tile ${page.tiles.length + 1}`);
    edit({ ...config, pages: replaceAt(config.pages, selection.page, { ...page, tiles: [...page.tiles, tile] }) });
    setSelection({ page: selection.page, tile: page.tiles.length });
  };

  const selectedTile = page && selection.tile !== null ? page.tiles[selection.tile] : undefined;

  return (
    <Panel title="Tiles" id="config" bodyClassName="p-0">
      <div className="flex flex-col gap-4 p-4">
        <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label="Pages">
          {config.pages.map((p, i) => (
            <button
              key={i}
              type="button"
              role="tab"
              aria-selected={i === selection.page}
              onClick={() => { setSelection({ page: i, tile: null }); }}
              className={`h-9 rounded-xs border px-3 font-mono text-[11px] uppercase tracking-[0.12em] ${
                i === selection.page ? "border-amber-dim bg-panel-700 text-amber" : "border-hairline bg-panel-800 text-ink-dim hover:text-ink"
              }`}
            >
              {p.title || `Page ${i + 1}`}
            </button>
          ))}
          <Button
            size="sm"
            disabled={config.pages.length >= MAX_PAGES}
            onClick={() => {
              const next = addPage(config, { title: `Page ${config.pages.length + 1}`, tiles: [] });
              edit(next);
              setSelection({ page: next.pages.length - 1, tile: null });
            }}
          >
            + Page
          </Button>
          {presets.length > 0 && (
            <div className="w-full sm:ml-auto sm:w-64">
              <Select
                aria-label="Add a preset page"
                value=""
                disabled={config.pages.length >= MAX_PAGES}
                onChange={(e) => { addPreset(e.target.value); }}
              >
                <option value="">Add a preset page…</option>
                {presets.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </Select>
            </div>
          )}
        </div>

        {config.pages.length === 0 && (
          <Notice tone="info">No pages yet. Add a page, or start from a preset such as “Energy: solar / battery / grid / load”.</Notice>
        )}

        {page && (
          <>
            <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
              <Field label="Page title" htmlFor="page-title">
                <TextInput id="page-title" value={page.title} maxLength={16} onChange={(e) => { edit({ ...config, pages: replaceAt(config.pages, selection.page, { ...page, title: e.target.value }) }); }} />
              </Field>
              <div className="flex gap-1">
                <Button size="sm" aria-label="Move page left" disabled={selection.page === 0} onClick={() => { edit({ ...config, pages: move(config.pages, selection.page, selection.page - 1) }); setSelection({ page: selection.page - 1, tile: null }); }}>
                  ←
                </Button>
                <Button size="sm" aria-label="Move page right" disabled={selection.page >= config.pages.length - 1} onClick={() => { edit({ ...config, pages: move(config.pages, selection.page, selection.page + 1) }); setSelection({ page: selection.page + 1, tile: null }); }}>
                  →
                </Button>
                <Button
                  size="sm"
                  variant="danger"
                  onClick={() => {
                    if (!window.confirm(`Remove the page “${page.title}” and its tiles?`)) return;
                    edit({ ...config, pages: removeAt(config.pages, selection.page) });
                    setSelection({ page: Math.max(0, selection.page - 1), tile: null });
                  }}
                >
                  Remove page
                </Button>
              </div>
            </div>

            <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3" aria-label={`Tiles on ${page.title}`}>
              {page.tiles.map((tile, i) => (
                <TileCard
                  key={i}
                  tile={tile}
                  selected={selection.tile === i}
                  invalid={Object.keys(tileProblems(tile)).length > 0}
                  onSelect={() => { setSelection({ page: selection.page, tile: i }); }}
                />
              ))}
              {page.tiles.length < MAX_TILES && (
                <li>
                  <button
                    type="button"
                    onClick={addTile}
                    className="flex h-full min-h-24 w-full items-center justify-center rounded-xs border border-dashed border-hairline-strong font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim hover:border-amber-dim hover:text-amber"
                  >
                    + Tile
                  </button>
                </li>
              )}
            </ul>
            {page.tiles.length === 0 && <p className="text-xs text-red">A page needs at least one tile.</p>}
          </>
        )}

        {page && selectedTile && selection.tile !== null && (
          <TileForm
            key={`${selection.page}-${selection.tile}`}
            tile={selectedTile}
            index={selection.tile}
            count={page.tiles.length}
            sources={sources}
            topics={topics}
            onChange={(tile) => { edit(updateTile(config, selection.page, selection.tile ?? 0, tile)); }}
            onMove={(to) => {
              const index = selection.tile ?? 0;
              edit({ ...config, pages: replaceAt(config.pages, selection.page, { ...page, tiles: move(page.tiles, index, to) }) });
              setSelection({ page: selection.page, tile: to });
            }}
            onRemove={() => {
              edit({ ...config, pages: replaceAt(config.pages, selection.page, { ...page, tiles: removeAt(page.tiles, selection.tile ?? 0) }) });
              setSelection({ page: selection.page, tile: null });
            }}
            onClose={() => { setSelection({ page: selection.page, tile: null }); }}
          />
        )}

        <Field label="Seconds per page" htmlFor="page-seconds" hint="Pages rotate; small displays show two tiles at a time.">
          <TextInput id="page-seconds" type="number" min={3} max={300} value={config.page_seconds} onChange={(e) => { edit({ ...config, page_seconds: Number(e.target.value) }); }} />
        </Field>
        {message && <Notice tone={message.tone}>{message.text}</Notice>}
      </div>
      <div className="sticky bottom-[calc(4.5rem+env(safe-area-inset-bottom))] flex flex-wrap items-center gap-2 border-t border-hairline bg-panel-900 px-4 py-3 lg:bottom-0">
        <Button variant="primary" onClick={save} busy={saving} disabled={!dirty}>
          Save
        </Button>
        <Button variant="ghost" disabled={!dirty || saving} onClick={() => { setConfig(saved); setSelection({ page: 0, tile: null }); setMessage(null); }}>
          Revert
        </Button>
        <span className="ml-auto font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-faint">
          {problems > 0 ? `${problems} to fix` : dirty ? "Unsaved changes" : "Saved"}
        </span>
      </div>
    </Panel>
  );
}

const LEVEL_CLASS = { none: "text-ink", good: "text-green", caution: "text-amber", alert: "text-red" } as const;

function levelOf(tile: Tile, value: number | null): keyof typeof LEVEL_CLASS {
  const { warn, alert, direction } = tile.thresholds;
  if (value === null || (warn === null && alert === null)) return "none";
  const beyond = (limit: number | null) => limit !== null && (direction === "above" ? value >= limit : value <= limit);
  if (beyond(alert)) return "alert";
  if (beyond(warn)) return "caution";
  return "good";
}

function formatValue(tile: Tile, preview: Preview): string {
  if (!preview.ok || preview.text === null) return "--";
  if (tile.kind === "ring") {
    if (ringFraction(tile, preview.value) === null) return "--";
    return tile.decimals === null ? preview.text : Number(preview.value).toFixed(tile.decimals);
  }
  if (tile.kind === "indicator") {
    const on = typeof preview.value === "boolean" ? preview.value : tile.on_values.map((v) => v.toLowerCase()).includes(preview.text.trim().toLowerCase());
    return on ? tile.on_text : tile.off_text;
  }
  if (typeof preview.value === "number" && tile.decimals !== null && tile.kind !== "text") return preview.value.toFixed(tile.decimals);
  return preview.text;
}

/** The tile's current value, refreshed while it is on screen. */
function usePreview(tile: Tile): Preview | null {
  const { api } = useApi();
  const [preview, setPreview] = useState<Preview | null>(null);
  const key = JSON.stringify([tile.source, tile.expression]);
  useEffect(() => {
    let cancelled = false;
    const run = () => {
      const [source, expression] = JSON.parse(key) as [Tile["source"], string];
      api.preview(source, expression).then(
        (p) => { if (!cancelled) setPreview(p); },
        (e: unknown) => {
          if (!cancelled) setPreview({ ok: false, text: null, value: null, raw: null, received_at: null, error: errorText(e), kind: "missing" });
        },
      );
    };
    const first = window.setTimeout(run, 400);
    const every = window.setInterval(() => { if (document.visibilityState === "visible") run(); }, 10000);
    return () => {
      cancelled = true;
      window.clearTimeout(first);
      window.clearInterval(every);
    };
  }, [api, key]);
  return preview;
}

function ProgressRing({ tile, preview }: { readonly tile: Tile; readonly preview: Preview | null }) {
  const fraction = preview?.ok ? ringFraction(tile, preview.value) : null;
  if (fraction === null) return null;
  const level = levelOf(tile, Number(preview?.value));
  return (
    <svg viewBox="0 0 32 32" className={`mr-2 inline-block size-7 shrink-0 align-middle ${level === "none" ? "text-amber" : LEVEL_CLASS[level]}`}
      role="img" aria-label={`${Math.round(100 * fraction)}% of range`} fill="none" strokeWidth={4}>
      <circle cx={16} cy={16} r={13} className="stroke-hairline-strong" />
      <circle cx={16} cy={16} r={13} transform="rotate(-90 16 16)" stroke="currentColor"
        pathLength={100} strokeDasharray={`${fraction * 100} 100`} />
    </svg>
  );
}

function TileCard({ tile, selected, invalid, onSelect }: { readonly tile: Tile; readonly selected: boolean; readonly invalid: boolean; readonly onSelect: () => void }) {
  const preview = usePreview(tile);
  const value = preview ? formatValue(tile, preview) : "…";
  const level = preview?.ok && typeof preview.value === "number" ? levelOf(tile, preview.value) : "none";
  return (
    <li>
      <button
        type="button"
        aria-pressed={selected}
        onClick={onSelect}
        className={`flex h-full min-h-24 w-full flex-col justify-between gap-1 rounded-xs border bg-panel-950 p-2.5 text-left transition-colors ${
          selected ? "border-amber" : invalid ? "border-red/60" : "border-hairline hover:border-hairline-strong"
        }`}
      >
        <span className="truncate font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-faint">{tile.label || "—"}</span>
        <span className={`truncate font-mono text-2xl leading-none tabular-nums ${preview?.ok ? LEVEL_CLASS[level] : "text-ink-faint"}`} data-testid="tile-value">
          {tile.kind === "ring" && <ProgressRing tile={tile} preview={preview} />}
          {value}
          {tile.unit && value !== "--" && tile.kind !== "indicator" && <span className="ml-1 text-xs text-ink-faint">{tile.unit}</span>}
        </span>
        <span className="truncate font-mono text-[10px] text-ink-faint">{sourceLabel(tile.source)}</span>
      </button>
    </li>
  );
}

function numberOrNull(text: string): number | null {
  if (text.trim() === "") return null;
  const n = Number(text);
  return Number.isFinite(n) ? n : null;
}

function TileForm({
  tile,
  index,
  count,
  sources,
  topics,
  onChange,
  onMove,
  onRemove,
  onClose,
}: {
  readonly tile: Tile;
  readonly index: number;
  readonly count: number;
  readonly sources: readonly CustomSource[];
  readonly topics: readonly string[];
  readonly onChange: (tile: Tile) => void;
  readonly onMove: (to: number) => void;
  readonly onRemove: () => void;
  readonly onClose: () => void;
}) {
  const problems = tileProblems(tile);
  const preview = usePreview(tile);
  const id = `tile-${index}`;
  const set = (patch: Partial<Tile>) => { onChange({ ...tile, ...patch }); };
  const numeric = tile.kind !== "text" && tile.kind !== "indicator";
  return (
    <section aria-label={`Tile ${index + 1}`} className="flex flex-col gap-3 rounded-xs border border-amber-dim/60 bg-panel-900 p-3">
      <div className="flex flex-wrap items-center gap-1">
        <h3 className="label-engraved mr-auto text-amber">Tile {index + 1}</h3>
        <Button size="sm" aria-label="Move tile earlier" disabled={index === 0} onClick={() => { onMove(index - 1); }}>
          ←
        </Button>
        <Button size="sm" aria-label="Move tile later" disabled={index >= count - 1} onClick={() => { onMove(index + 1); }}>
          →
        </Button>
        <Button size="sm" variant="danger" onClick={onRemove}>
          Remove
        </Button>
        <Button size="sm" variant="ghost" onClick={onClose}>
          Done
        </Button>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Label" htmlFor={`${id}-label`} error={problems.label}>
          <TextInput id={`${id}-label`} value={tile.label} maxLength={16} onChange={(e) => { set({ label: e.target.value }); }} />
        </Field>
        <Field label="Shows as" htmlFor={`${id}-kind`}>
          <Select id={`${id}-kind`} value={tile.kind} onChange={(e) => { set({ kind: e.target.value as TileKind }); }}>
            {TILE_KINDS.map((k) => (
              <option key={k.kind} value={k.kind}>
                {k.label}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <SourcePicker idPrefix={id} value={tile.source} sources={sources} topics={topics} error={problems.source} onChange={(source) => { set({ source }); }} />
      {tile.kind === "pushed" ? (
        <p className="text-xs leading-relaxed text-ink-faint">
          Shows a push key&apos;s value (or text, or list) with its unit, level colour, progress bar and expiry. Pick a push key as the source.
        </p>
      ) : (
      <Field
        label="Value"
        htmlFor={`${id}-expr`}
        hint={
          <>
            A path and formatters, e.g. <code className="font-mono">value | round(1)</code>, <code className="font-mono">state | number</code>,{" "}
            <code className="font-mono">attributes.temperature</code>. Empty: the whole payload.
          </>
        }
      >
        <TextInput id={`${id}-expr`} value={tile.expression} maxLength={256} spellCheck={false} autoCapitalize="off" placeholder="value" onChange={(e) => { set({ expression: e.target.value }); }} />
      </Field>
      )}
      {tile.kind === "ring" && <p className="text-xs text-ink-dim">Min sets the empty ring and Max sets the full ring. The number shows the measured value.</p>}
      <PreviewBox preview={preview} tile={tile} />
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {tile.kind !== "indicator" && (
          <Field label="Unit" htmlFor={`${id}-unit`} error={problems.unit}>
            <TextInput id={`${id}-unit`} value={tile.unit} maxLength={8} placeholder="W" onChange={(e) => { set({ unit: e.target.value }); }} />
          </Field>
        )}
        {numeric && (
          <Field label="Decimals" htmlFor={`${id}-decimals`}>
            <Select id={`${id}-decimals`} value={tile.decimals === null ? "" : String(tile.decimals)} onChange={(e) => { set({ decimals: e.target.value === "" ? null : Number(e.target.value) }); }}>
              <option value="">Auto</option>
              {[0, 1, 2, 3].map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </Select>
          </Field>
        )}
        {(tile.kind === "gauge" || tile.kind === "ring" || tile.kind === "sparkline") && (
          <>
            <Field label="Min" htmlFor={`${id}-min`}>
              <TextInput id={`${id}-min`} type="number" value={tile.min} onChange={(e) => { set({ min: Number(e.target.value) }); }} />
            </Field>
            <Field label="Max" htmlFor={`${id}-max`} error={problems.max}>
              <TextInput id={`${id}-max`} type="number" value={tile.max} onChange={(e) => { set({ max: Number(e.target.value) }); }} />
            </Field>
          </>
        )}
      </div>
      {tile.kind === "indicator" && (
        <div className="grid grid-cols-2 gap-3">
          <Field label="Counts as on" htmlFor={`${id}-on`} hint="Comma-separated, any case." className="col-span-2">
            <TextInput id={`${id}-on`} value={tile.on_values.join(", ")} onChange={(e) => { set({ on_values: e.target.value.split(",").map((v) => v.trim()).filter(Boolean).slice(0, 12) }); }} />
          </Field>
          <Field label="On text" htmlFor={`${id}-on-text`}>
            <TextInput id={`${id}-on-text`} value={tile.on_text} maxLength={10} onChange={(e) => { set({ on_text: e.target.value }); }} />
          </Field>
          <Field label="Off text" htmlFor={`${id}-off-text`}>
            <TextInput id={`${id}-off-text`} value={tile.off_text} maxLength={10} onChange={(e) => { set({ off_text: e.target.value }); }} />
          </Field>
          <Field label="On colour" htmlFor={`${id}-on-colour`}>
            <input id={`${id}-on-colour`} type="color" value={tile.on_color} onChange={(e) => { set({ on_color: e.target.value }); }} className="h-10 w-full rounded-xs border border-hairline bg-panel-950" />
          </Field>
          <Field label="Off colour" htmlFor={`${id}-off-colour`}>
            <input id={`${id}-off-colour`} type="color" value={tile.off_color} onChange={(e) => { set({ off_color: e.target.value }); }} className="h-10 w-full rounded-xs border border-hairline bg-panel-950" />
          </Field>
        </div>
      )}
      {numeric && (
        <fieldset className="flex flex-col gap-3 rounded-xs border border-hairline p-3">
          <legend className="px-1 font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">Thresholds</legend>
          <div className="grid grid-cols-3 gap-2">
            <Field label="High is" htmlFor={`${id}-dir`}>
              <Select id={`${id}-dir`} value={tile.thresholds.direction} onChange={(e) => { set({ thresholds: { ...tile.thresholds, direction: e.target.value === "below" ? "below" : "above" } }); }}>
                <option value="above">Bad</option>
                <option value="below">Good</option>
              </Select>
            </Field>
            <Field label="Amber at" htmlFor={`${id}-warn`}>
              <TextInput id={`${id}-warn`} type="number" value={tile.thresholds.warn ?? ""} onChange={(e) => { set({ thresholds: { ...tile.thresholds, warn: numberOrNull(e.target.value) } }); }} />
            </Field>
            <Field label="Red at" htmlFor={`${id}-alert`}>
              <TextInput id={`${id}-alert`} type="number" value={tile.thresholds.alert ?? ""} onChange={(e) => { set({ thresholds: { ...tile.thresholds, alert: numberOrNull(e.target.value) } }); }} />
            </Field>
          </div>
          {problems.thresholds && <p role="alert" className="text-xs text-red">{problems.thresholds}</p>}
          <SwitchRow
            label="Raise an event on red"
            hint="tiles/threshold: add a trigger on the Automation page to take over the display."
            checked={tile.thresholds.emit_event}
            onChange={(emit_event) => { set({ thresholds: { ...tile.thresholds, emit_event } }); }}
          />
        </fieldset>
      )}
    </section>
  );
}

function PreviewBox({ preview, tile }: { readonly preview: Preview | null; readonly tile: Tile }) {
  if (!preview) return <p className="font-mono text-[11px] text-ink-faint">Reading the source…</p>;
  if (!preview.ok) return <Notice tone="warn">{preview.error ?? "No value yet."}</Notice>;
  return (
    <div className="flex flex-col gap-1 rounded-xs border border-hairline bg-panel-950 p-2">
      <p className="flex items-baseline justify-between gap-2">
        <span className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-faint">Now</span>
        <span className="font-mono text-lg text-amber" data-testid="tile-preview">
          {tile.kind === "ring" && <ProgressRing tile={tile} preview={preview} />}
          {formatValue(tile, preview)}
          {tile.unit && formatValue(tile, preview) !== "--" && tile.kind !== "indicator" && <span className="ml-1 text-xs text-ink-faint">{tile.unit}</span>}
        </span>
      </p>
      {preview.raw && <p className="break-all font-mono text-[11px] text-ink-faint">Payload: {preview.raw}</p>}
    </div>
  );
}
