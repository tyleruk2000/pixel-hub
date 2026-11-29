import { useId } from "react";
import { scalarPaths } from "../../dashboard/adapters";
import { arrayPaths } from "../../dashboard/genericAdapters";
import type { Json, WidgetContent } from "../../dashboard/model";
import { widgetSpec, type Field } from "../../dashboard/widgets/catalogue";
import { Field as FormField, Select, TextInput, Toggle } from "../../components/ui";
import { inputClass } from "../../components/styles";

export interface AppChoice {
  readonly id: string;
  readonly name: string;
}

interface WidgetFieldsProps {
  readonly widget: WidgetContent;
  readonly titleLabel?: string;
  readonly apps: readonly AppChoice[];
  readonly stateOf: (app: string) => unknown;
  readonly onChange: (change: (widget: WidgetContent) => WidgetContent, key: string) => void;
}

/** Shared content fields for a grid widget and a widget inside a stack. */
export function WidgetFields({ widget, titleLabel = "Title", apps, stateOf, onChange }: WidgetFieldsProps) {
  const id = useId();
  const spec = widgetSpec(widget.type);
  const setOption = (key: string, value: Json) => {
    onChange((w) => ({ ...w, options: { ...w.options, [key]: value } }), `option:${key}`);
  };
  return (
    <>
      <FormField label={titleLabel} htmlFor={`${id}-title`} hint={spec?.bare ? "Empty draws the widget edge to edge." : "Empty uses the widget's name."}>
        <TextInput
          id={`${id}-title`}
          value={widget.title ?? ""}
          maxLength={60}
          onChange={(event) => {
            const value = event.target.value;
            onChange((w) => ({ ...w, title: value === "" ? null : value }), "title");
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
              onChange((w) => ({ ...w, app: value || null }), "app");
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
    </>
  );
}

function OptionField({ widget, field, state, onSet }: { readonly widget: WidgetContent; readonly field: Field; readonly state: unknown; readonly onSet: (key: string, value: Json) => void }) {
  const id = useId();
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
            step={field.integer ? 1 : "any"}
            min={field.min}
            max={field.max}
            value={typeof value === "number" ? value : ""}
            onChange={(event) => {
              const { value: raw } = event.target;
              if (raw === "") {
                if (field.optional) onSet(field.key, null);
                return;
              }
              const number = Number(raw);
              if (!Number.isFinite(number)) return;
              const n = field.integer ? Math.round(number) : number;
              onSet(field.key, Math.max(field.min ?? n, Math.min(field.max ?? n, n)));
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
    case "array-path":
      return (
        <FormField label={field.label} htmlFor={id} hint={field.hint}>
          <TextInput
            id={id}
            list={`${id}-values`}
            value={typeof value === "string" ? value : ""}
            maxLength={120}
            onChange={(event) => { onSet(field.key, event.target.value); }}
          />
          <datalist id={`${id}-values`}>
            {arrayPaths(state).map((path) => <option key={path} value={path} />)}
          </datalist>
        </FormField>
      );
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

