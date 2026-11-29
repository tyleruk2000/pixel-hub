/** Settings of the selected widget(s): title, app, options, look and exact place. */

import { scalarPaths } from "../../dashboard/adapters";
import type { Alignment } from "../../dashboard/edit";
import type { Accent, Json, Rect, Widget } from "../../dashboard/model";
import { ACCENTS } from "../../dashboard/themes";
import { widgetSpec, type Field } from "../../dashboard/widgets/catalogue";
import { Button, Field as FormField, Select, TextInput, Toggle } from "../../components/ui";
import { inputClass } from "../../components/styles";

export interface AppChoice {
  readonly id: string;
  readonly name: string;
}

export interface InspectorProps {
  readonly widgets: readonly Widget[];
  readonly rect: (id: string) => Rect | undefined;
  readonly columns: number;
  readonly apps: readonly AppChoice[];
  /** The bound app's current state, for the value picker. */
  readonly stateOf: (app: string) => unknown;
  readonly onChange: (id: string, change: (widget: Widget) => Widget, key: string) => void;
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
        <p className="text-sm text-ink-dim">{widgets.length} widgets selected. Line them up with the first one you picked.</p>
        <div className="grid grid-cols-2 gap-2">
          {(["left", "top", "width", "height"] as const).map((how) => (
            <Button key={how} size="sm" onClick={() => {
              props.onAlign(how);
            }}>
              {{ left: "Align left", top: "Align top", width: "Same width", height: "Same height" }[how]}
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
  const setOption = (key: string, value: Json) => {
    onChange(id, (w) => ({ ...w, options: { ...w.options, [key]: value } }), `${id}:${key}`);
  };
  const appearance = widget.appearance ?? {};
  return (
    <div className="grid gap-4">
      <div>
        <p className="label-engraved text-amber-dim">{spec?.category ?? "Widget"}</p>
        <p className="mt-1 text-base font-semibold text-ink">{spec?.name ?? widget.type}</p>
        {spec && <p className="mt-1 text-xs leading-relaxed text-ink-faint">{spec.description}</p>}
      </div>
      <FormField label="Title" htmlFor={`${id}-title`} hint={spec?.bare ? "Empty draws the widget edge to edge." : "Empty uses the widget's name."}>
        <TextInput
          id={`${id}-title`}
          value={widget.title ?? ""}
          maxLength={60}
          onChange={(event) => {
            const value = event.target.value;
            onChange(id, (w) => ({ ...w, title: value === "" ? null : value }), `${id}:title`);
          }}
        />
      </FormField>
      {spec?.binding.kind === "any" && (
        <FormField label="App" htmlFor={`${id}-app`}>
          <Select
            id={`${id}-app`}
            value={widget.app ?? ""}
            onChange={(event) => {
              const value = event.target.value;
              onChange(id, (w) => ({ ...w, app: value || null }), `${id}:app`);
            }}
          >
            <option value="">Choose an app</option>
            {apps.map((app) => (
              <option key={app.id} value={app.id}>
                {app.name}
              </option>
            ))}
          </Select>
        </FormField>
      )}
      {spec?.fields.map((field) => (
        <OptionField key={field.key} widget={widget} field={field} state={widget.app ? stateOf(widget.app) : undefined} onSet={setOption} />
      ))}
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

function OptionField({ widget, field, state, onSet }: { readonly widget: Widget; readonly field: Field; readonly state: unknown; readonly onSet: (key: string, value: Json) => void }) {
  const id = `${widget.id}-${field.key}`;
  const value = widget.options[field.key] ?? widgetSpec(widget.type)?.defaults[field.key] ?? null;
  switch (field.kind) {
    case "toggle":
      return (
        <div className="flex items-center justify-between gap-3">
          <span className="font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">{field.label}</span>
          <Toggle
            label={field.label}
            checked={value === true}
            onChange={(on) => {
              onSet(field.key, on);
            }}
          />
        </div>
      );
    case "select":
      return (
        <FormField label={field.label} htmlFor={id} hint={field.hint}>
          <Select
            id={id}
            value={typeof value === "string" ? value : ""}
            onChange={(event) => {
              onSet(field.key, event.target.value);
            }}
          >
            {field.choices?.map((choice) => (
              <option key={choice.value} value={choice.value}>
                {choice.label}
              </option>
            ))}
          </Select>
        </FormField>
      );
    case "number":
      return (
        <FormField label={field.label} htmlFor={id} hint={field.hint}>
          <TextInput
            id={id}
            type="number"
            min={field.min}
            max={field.max}
            value={typeof value === "number" ? value : ""}
            onChange={(event) => {
              const n = Number(event.target.value);
              if (event.target.value !== "" && Number.isFinite(n)) onSet(field.key, Math.max(field.min ?? n, Math.min(field.max ?? n, n)));
            }}
          />
        </FormField>
      );
    case "textarea":
      return (
        <FormField label={field.label} htmlFor={id} hint={field.hint}>
          <textarea
            id={id}
            className={`${inputClass} h-24 py-2 font-sans`}
            maxLength={2000}
            value={typeof value === "string" ? value : ""}
            onChange={(event) => {
              onSet(field.key, event.target.value);
            }}
          />
        </FormField>
      );
    case "zones":
      return (
        <FormField label={field.label} htmlFor={id} hint={field.hint}>
          <textarea
            id={id}
            className={`${inputClass} h-20 py-2`}
            value={Array.isArray(value) ? value.filter((v) => typeof v === "string").join("\n") : ""}
            onChange={(event) => {
              onSet(
                field.key,
                event.target.value
                  .split("\n")
                  .map((z) => z.trim())
                  .filter(Boolean)
                  .slice(0, 8),
              );
            }}
          />
        </FormField>
      );
    case "path": {
      const paths = scalarPaths(state);
      return (
        <FormField label={field.label} htmlFor={id} hint={paths.length === 0 ? "Choose an app first; its values appear once it sends data." : field.hint}>
          <Select
            id={id}
            value={typeof value === "string" ? value : ""}
            onChange={(event) => {
              onSet(field.key, event.target.value);
            }}
          >
            <option value="">Choose a value</option>
            {typeof value === "string" && value && !paths.includes(value) && <option value={value}>{value}</option>}
            {paths.map((path) => (
              <option key={path} value={path}>
                {path}
              </option>
            ))}
          </Select>
        </FormField>
      );
    }
    default:
      return (
        <FormField label={field.label} htmlFor={id} hint={field.hint}>
          <TextInput
            id={id}
            value={typeof value === "string" ? value : ""}
            maxLength={120}
            onChange={(event) => {
              onSet(field.key, event.target.value);
            }}
          />
        </FormField>
      );
  }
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
