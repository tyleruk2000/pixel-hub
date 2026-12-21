/** The widget palette: search, add at the first free place, or drag to the canvas. */

import { useState } from "react";
import type { AppInfo } from "../../api/types";
import { AppGlyph } from "../../components/icons";
import { Select } from "../../components/ui";
import { categoryCounts, groupApps, type CategoryFilter } from "../../lib/catalogue";
import { CATEGORIES, WIDGETS, paletteSpec, type WidgetSpec } from "../../dashboard/widgets/catalogue";
import { inputClass } from "../../components/styles";

export const PALETTE_WIDGET_TYPE = "application/x-pixelhub-widget";

interface PaletteProps {
  readonly catalogue: readonly AppInfo[];
  readonly appsOnly: boolean;
  readonly installed: ReadonlySet<string>;
  readonly onAdd: (spec: WidgetSpec) => void;
}

export function Palette({ catalogue, appsOnly, installed, onAdd }: PaletteProps) {
  const [filter, setFilter] = useState<CategoryFilter>("all");
  const [query, setQuery] = useState("");
  const q = query.trim().toLowerCase();
  const sections = appsOnly || q ? groupApps(catalogue, filter, q) : [];
  const matches = appsOnly ? [] : WIDGETS.filter((w) => !q || `${w.name} ${w.description} ${w.category}`.toLowerCase().includes(q));
  return (
    <div className="flex min-h-0 flex-col gap-3">
      <div className="sticky -top-3 z-10 grid gap-2 bg-panel-900 py-2">
        <input
          type="search"
          value={query}
          placeholder={appsOnly ? "Find an app" : "Search widgets and apps"}
          aria-label={appsOnly ? "Search apps" : "Search widgets"}
          className={inputClass}
          onChange={(event) => { setQuery(event.target.value); }}
        />
        {appsOnly && <Select aria-label="App category" value={filter}
          onChange={(event) => { setFilter(event.target.value as CategoryFilter); }}>
          <option value="all">All categories ({catalogue.length})</option>
          {categoryCounts(catalogue).map(({ category, count }) =>
            <option key={category.id} value={category.id}>{category.label} ({count})</option>)}
        </Select>}
      </div>
      {matches.length === 0 && sections.length === 0 && (
        <p role="status" className="text-sm text-ink-dim">No matches. Try a different search{appsOnly && " or category"}.</p>
      )}
      {sections.length > 0 && (
        <div className="grid gap-3" role="group" aria-label="App screens">
          <p className="text-xs leading-relaxed text-ink-dim">Choose an app to add its full screen. Uses shared app settings.</p>
          {sections.map(({ category, apps }) => (
            <section key={category.id}>
              <h3 className="label-engraved mb-1.5 text-ink-faint">{category.label}</h3>
              {apps.map(({ id, manifest, enabled }) => (
                <button key={id} type="button" aria-label={`Add ${manifest.name} screen`}
                  className="ed-palette-item group flex min-h-12 w-full items-center gap-3 rounded-xs border border-transparent px-2 py-1.5 text-left text-sm text-ink hover:border-hairline-strong hover:bg-panel-800 disabled:opacity-60"
                  disabled={!enabled} draggable={enabled}
                  onDragStart={(event) => {
                    event.dataTransfer.setData(PALETTE_WIDGET_TYPE, `app:${id}`);
                    event.dataTransfer.effectAllowed = "copy";
                  }}
                  onClick={() => {
                    const spec = paletteSpec(`app:${id}`);
                    if (spec) onAdd(spec);
                  }}>
                  <AppGlyph icon={manifest.icon} art={manifest.icon_art} lit={enabled} className="size-8 shrink-0" />
                  <span className="min-w-0 flex-1 group-hover:text-amber [overflow-wrap:anywhere]">{manifest.name}</span>
                  {enabled ? <span aria-hidden="true" className="text-lg text-amber">+</span> : <span className="text-xs">Disabled</span>}
                </button>
              ))}
            </section>
          ))}
          {catalogue.some((app) => !app.enabled) && <a className="text-sm text-amber hover:underline" href="/apps?screen=main">Enable apps in Applications</a>}
        </div>
      )}
      {CATEGORIES.map((category) => {
        const items = matches.filter((w) => w.category === category);
        if (items.length === 0) return null;
        return (
          <section key={category} aria-label={category}>
            <h3 className="label-engraved mb-1.5 text-ink-faint">{category}</h3>
            <ul className="grid gap-1">
              {items.map((spec) => {
                const missing = spec.binding.kind === "fixed" && !spec.binding.app.startsWith("@") && !installed.has(spec.binding.app);
                return (
                  <li key={spec.type}>
                    <button
                      type="button"
                      disabled={missing}
                      draggable={!missing}
                      onDragStart={(event) => {
                        if (missing) return;
                        event.dataTransfer.setData(PALETTE_WIDGET_TYPE, spec.type);
                        event.dataTransfer.effectAllowed = "copy";
                      }}
                      onClick={() => {
                        onAdd(spec);
                      }}
                      className="ed-palette-item group flex w-full items-start gap-3 rounded-xs border border-transparent px-2 py-2 text-left hover:border-hairline-strong hover:bg-panel-800 disabled:opacity-40"
                      aria-label={`Add ${spec.name}`}
                    >
                      <WidgetGlyph spec={spec} />
                      <span className="min-w-0 flex-1">
                        <span className="block text-sm font-medium text-ink group-hover:text-amber">{spec.name}</span>
                        <span className="block text-xs leading-snug text-ink-faint">{missing ? "Needs an app that is not installed" : spec.description}</span>
                      </span>
                      <span aria-hidden="true" className="mt-0.5 font-mono text-[10px] text-ink-faint">
                        {spec.size.w}×{spec.size.h}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

/** A tiny proportional block showing the widget's default footprint. */
function WidgetGlyph({ spec }: { readonly spec: WidgetSpec }) {
  const w = Math.min(spec.size.w, 6) * 4;
  const h = Math.min(spec.size.h, 4) * 4;
  return (
    <svg viewBox="0 0 26 18" className="mt-0.5 h-[18px] w-[26px] shrink-0" aria-hidden="true">
      <rect x="0.5" y="0.5" width="25" height="17" className="fill-panel-950 stroke-hairline" />
      <rect x={(26 - w) / 2} y={(18 - h) / 2} width={w} height={h} rx="0.6" className="fill-amber-dim group-hover:fill-amber" />
    </svg>
  );
}
