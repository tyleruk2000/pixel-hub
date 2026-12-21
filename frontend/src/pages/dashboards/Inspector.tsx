/** Settings of the selected widget(s): title, app, options, look and exact place. */

import type { Alignment } from "../../dashboard/edit";
import type { Accent, Rect, Widget } from "../../dashboard/model";
import { ACCENTS } from "../../dashboard/themes";
import { widgetSpec } from "../../dashboard/widgets/catalogue";
import { Button, Toggle } from "../../components/ui";
import { inputClass } from "../../components/styles";

import { StackEditor } from "./StackEditor";
import { WidgetFields, type AppChoice } from "./WidgetFields";

export type { AppChoice } from "./WidgetFields";

export interface InspectorProps {
  readonly widgets: readonly Widget[];
  readonly rect: (id: string) => Rect | undefined;
  readonly columns: number;
  readonly apps: readonly AppChoice[];
  /** The bound app's current state, for the value picker. */
  readonly stateOf: (app: string) => unknown;
  readonly onChange: (id: string, change: (widget: Widget) => Widget, key: string | null) => void;
  readonly onPlace: (id: string, rect: Rect) => boolean;
  readonly onDuplicate: () => void;
  readonly onDelete: () => void;
  readonly onAlign: (how: Alignment) => void;
}

export function Inspector(props: InspectorProps) {
  const { widgets } = props;
  if (widgets.length === 0) return null;
  if (widgets.length > 1) {
    return (
      <div className="grid gap-3">
        <p className="text-sm text-ink-dim">{widgets.length} widgets selected. Drag them together or line them up with the first widget you picked.</p>
        <div className="grid grid-cols-2 gap-2">
          {(["left", "right", "top", "bottom", "width", "height"] as const).map((how) => (
            <Button key={how} size="sm" onClick={() => {
              props.onAlign(how);
            }}>
              {{ left: "Align left", right: "Align right", top: "Align top", bottom: "Align bottom", width: "Same width", height: "Same height" }[how]}
            </Button>
          ))}
        </div>
        <div className="flex gap-2">
          <Button size="sm" onClick={props.onDuplicate}>
            Duplicate
          </Button>
          <Button size="sm" variant="danger" onClick={props.onDelete}>
            Delete
          </Button>
        </div>
      </div>
    );
  }
  const widget = widgets[0];
  if (!widget) return null;
  return <SingleInspector {...props} widget={widget} />;
}

function SingleInspector({ widget, rect, columns, apps, stateOf, onChange, onPlace, onDuplicate, onDelete }: InspectorProps & { readonly widget: Widget }) {
  const spec = widgetSpec(widget.type);
  const id = widget.id;
  const place = rect(id);
  const appearance = widget.appearance ?? {};
  return (
    <div className="grid gap-4">
      <div>
        <p className="label-engraved text-amber-dim">{spec?.category ?? "Widget"}</p>
        <p className="mt-1 text-base font-semibold text-ink">{spec?.name ?? widget.type}</p>
        {spec && <p className="mt-1 text-xs leading-relaxed text-ink-faint">{spec.description}</p>}
      </div>
      <WidgetFields
        widget={widget}
        apps={apps}
        stateOf={stateOf}
        onChange={(change, key) => { onChange(id, (w) => ({ ...w, ...change(w) }), `${id}:${key}`); }}
      />
      {widget.type === "stack" && <StackEditor key={id} widget={widget} apps={apps} stateOf={stateOf} onChange={onChange} />}
      <fieldset className="grid gap-3">
        <legend className="label-engraved mb-2 text-ink-faint">Look</legend>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-ink-dim">Accent</span>
          <AccentPicker
            value={appearance.accent ?? null}
            onChange={(accent) => {
              onChange(id, (w) => ({ ...w, appearance: { ...w.appearance, accent } }), `${id}:accent`);
            }}
          />
        </div>
        <div className="flex flex-wrap gap-4">
          <label className="flex items-center gap-2 text-xs text-ink-dim">
            <Toggle
              label="Frame"
              checked={appearance.frame !== false}
              onChange={(on) => {
                onChange(id, (w) => ({ ...w, appearance: { ...w.appearance, frame: on ? null : false } }), `${id}:frame`);
              }}
            />
            Frame
          </label>
          <label className="flex items-center gap-2 text-xs text-ink-dim">
            <Toggle
              label="Title strip"
              checked={appearance.title !== false}
              onChange={(on) => {
                onChange(id, (w) => ({ ...w, appearance: { ...w.appearance, title: on ? null : false } }), `${id}:titlestrip`);
              }}
            />
            Title strip
          </label>
        </div>
      </fieldset>
      {place && (
        <fieldset className="grid gap-2">
          <legend className="label-engraved mb-2 text-ink-faint">Place on the grid</legend>
          <div className="grid grid-cols-4 gap-2">
            {(["x", "y", "w", "h"] as const).map((key) => (
              <label key={key} className="grid gap-1 text-[11px] text-ink-faint">
                {{ x: "Column", y: "Row", w: "Width", h: "Height" }[key]}
                <input
                  type="number"
                  className={inputClass}
                  min={key === "w" || key === "h" ? 1 : 1}
                  max={key === "x" ? columns : key === "w" ? columns : 96}
                  value={key === "x" || key === "y" ? place[key] + 1 : place[key]}
                  onChange={(event) => {
                    const raw = Number(event.target.value);
                    if (!Number.isFinite(raw)) return;
                    const value = key === "x" || key === "y" ? raw - 1 : raw;
                    onPlace(id, { ...place, [key]: value });
                  }}
                />
              </label>
            ))}
          </div>
          <p className="text-xs text-ink-faint">On the canvas: drag to move, drag the corner to resize; arrow keys move, Shift and arrows resize.</p>
        </fieldset>
      )}
      <div className="flex gap-2">
        <Button size="sm" onClick={onDuplicate}>
          Duplicate
        </Button>
        <Button size="sm" variant="danger" onClick={onDelete}>
          Delete
        </Button>
      </div>
    </div>
  );
}

const SWATCH: Readonly<Record<Accent, string>> = {
  amber: "#ffb000",
  green: "#5fd38a",
  cyan: "#4fc3d9",
  red: "#ff5b3a",
  violet: "#b88cff",
  ink: "#dde1d9",
};

export function AccentPicker({ value, onChange, inherit = true }: { readonly value: Accent | null; readonly onChange: (accent: Accent | null) => void; readonly inherit?: boolean }) {
  return (
    <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Accent colour">
      {inherit && (
        <button
          type="button"
          role="radio"
          aria-checked={value === null}
          title="Inherit"
          onClick={() => {
            onChange(null);
          }}
          className={`h-7 rounded-xs border px-2 font-mono text-[10px] uppercase tracking-[0.1em] ${value === null ? "border-amber text-amber" : "border-hairline text-ink-faint"}`}
        >
          Auto
        </button>
      )}
      {ACCENTS.map((accent) => (
        <button
          key={accent.id}
          type="button"
          role="radio"
          aria-checked={value === accent.id}
          aria-label={accent.name}
          title={accent.name}
          onClick={() => {
            onChange(accent.id);
          }}
          className={`size-7 rounded-xs border ${value === accent.id ? "border-ink" : "border-hairline"} p-1`}
        >
          <span className="block size-full rounded-[1px]" style={{ background: SWATCH[accent.id] }} />
        </button>
      ))}
    </div>
  );
}
