/** The widget palette: search, add at the first free place, or drag to the canvas. */

import { useState } from "react";
import { CATEGORIES, WIDGETS, type WidgetSpec } from "../../dashboard/widgets/catalogue";
import { inputClass } from "../../components/styles";

export const PALETTE_WIDGET_TYPE = "application/x-pixelhub-widget";

export function Palette({ installed, onAdd }: { readonly installed: ReadonlySet<string>; readonly onAdd: (spec: WidgetSpec) => void }) {
  const [query, setQuery] = useState("");
  const q = query.trim().toLowerCase();
  const matches = WIDGETS.filter((w) => !q || `${w.name} ${w.description} ${w.category}`.toLowerCase().includes(q));
  return (
    <div className="flex min-h-0 flex-col gap-3">
      <input
        type="search"
        value={query}
        placeholder={`Search ${WIDGETS.length} widgets`}
        aria-label="Search widgets"
        className={inputClass}
        onChange={(event) => {
          setQuery(event.target.value);
        }}
      />
      {matches.length === 0 && <p className="text-sm text-ink-faint">No widget matches “{query}”.</p>}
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
