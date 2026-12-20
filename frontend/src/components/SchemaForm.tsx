import { useMemo } from "react";
import { activeField, swatchHex, type FieldSpec, type FormValue, type FormValues } from "../lib/schemaForm";
import { timeZones } from "../lib/timezones";
import { Friends, Studio } from "./ArtStudio";
import { ScenePicker } from "./ScenePicker";
import { inputClass } from "./styles";
import { Field, Select, TextInput, Toggle } from "./ui";

interface SchemaFormProps {
  readonly idPrefix: string;
  readonly appId: string;
  readonly specs: readonly FieldSpec[];
  readonly values: FormValues;
  readonly errors: Readonly<Record<string, string>>;
  readonly onChange: (name: string, value: FormValue) => void;
  readonly disabled?: boolean;
}

function hintFor(spec: FieldSpec): string | undefined {
  const parts: string[] = [];
  if (spec.description) parts.push(spec.description);
  const low = spec.minimum ?? spec.exclusiveMinimum;
  const high = spec.maximum ?? spec.exclusiveMaximum;
  if (low !== undefined && high !== undefined) parts.push(`Range ${low}–${high}.`);
  else if (low !== undefined) parts.push(`At least ${low}.`);
  else if (high !== undefined) parts.push(`At most ${high}.`);
  return parts.length ? parts.join(" ") : undefined;
}

/** Inputs generated from an app's config schema; validation messages show per field. */
export function SchemaForm({ idPrefix, appId, specs, values, errors, onChange, disabled = false }: SchemaFormProps) {
  const zones = useMemo(() => timeZones(), []);
  // Switches read best as one column of toggles after the inputs.
  const active = specs.filter((spec) => activeField(spec, values));
  const scene = appId === "living_city" ? active.find(spec => spec.name === "scene") : undefined;
  const art = active.find(spec => (appId === "pets" && spec.name === "species") || (appId === "aquarium" && spec.name === "theme") || (appId === "pixel_studio" && spec.name === "asset"));
  const inputs = active.filter((spec) => spec.kind !== "boolean" && spec !== scene && spec !== art);
  const switches = active.filter((spec) => spec.kind === "boolean");
  return (
    <div className="flex flex-col gap-5">
      {art && (appId==="pixel_studio" ? <Studio values={values} onChange={onChange} disabled={disabled}/> :
        <Friends app={appId} spec={art} values={values} onChange={onChange} disabled={disabled}/>)}
      {scene && <ScenePicker values={values} disabled={disabled} error={errors.scene} onChange={onChange} />}
      {inputs.length > 0 && <div className="grid gap-x-5 gap-y-4 sm:grid-cols-2">{inputs.map(renderField)}</div>}
      {switches.length > 0 && <div className="grid gap-x-5 border-t border-hairline sm:grid-cols-2">{switches.map(renderField)}</div>}
    </div>
  );

  function renderField(spec: FieldSpec) {
        const id = `${idPrefix}-${spec.name}`;
        const value = values[spec.name] ?? "";
        const error = errors[spec.name];
        const described = error ? `${id}-error` : hintFor(spec) ? `${id}-hint` : undefined;
        const common = { id, disabled, "aria-describedby": described, invalid: error !== undefined };
        const text = typeof value === "string" ? value : "";
        const set = (next: FormValue) => {
          onChange(spec.name, next);
        };

        if (spec.kind === "boolean") {
          return (
            <div key={spec.name} className="flex min-w-0 items-start justify-between gap-4 border-b border-hairline/60 py-3">
              <div className="min-w-0">
                <span id={`${id}-label`} className="font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">
                  {spec.label}
                </span>
                {spec.description && <p className="mt-1 text-xs leading-relaxed text-ink-faint">{spec.description}</p>}
                {error && (
                  <p role="alert" className="mt-1 text-xs text-red">
                    {error}
                  </p>
                )}
              </div>
              <Toggle id={id} checked={value === true} onChange={set} label={spec.label} disabled={disabled} />
            </div>
          );
        }

        let control;
        switch (spec.kind) {
          case "enum":
            control = (
              <Select {...common} value={text} onChange={(e) => { set(e.target.value); }}>
                {spec.nullable && <option value="">Default (follow system)</option>}
                {spec.options.map((option) => (
                  <option key={option.key} value={option.key}>
                    {option.label}
                  </option>
                ))}
              </Select>
            );
            break;
          case "timezone":
            control = (
              <Select {...common} value={text} onChange={(e) => { set(e.target.value); }}>
                {spec.nullable && <option value="">Default (follow system)</option>}
                {text && !zones.includes(text) && <option value={text}>{text}</option>}
                {zones.map((zone) => (
                  <option key={zone} value={zone}>
                    {zone}
                  </option>
                ))}
              </Select>
            );
            break;
          case "color":
            control = (
              <div className="flex gap-1">
                <input
                  type="color"
                  aria-label={`${spec.label} picker`}
                  value={swatchHex(value)}
                  disabled={disabled}
                  onChange={(e) => { set(e.target.value); }}
                  className="h-10 w-12 shrink-0 cursor-pointer rounded-xs border border-hairline bg-panel-950 p-1"
                />
                <TextInput
                  {...common}
                  value={text}
                  placeholder={spec.nullable ? "Default" : "#rrggbb or a name"}
                  spellCheck={false}
                  autoCapitalize="off"
                  onChange={(e) => { set(e.target.value); }}
                />
              </div>
            );
            break;
          case "list":
            control = (
              <TextInput
                {...common}
                value={text}
                placeholder="Separate with commas"
                spellCheck={false}
                autoCapitalize="characters"
                onChange={(e) => { set(e.target.value); }}
              />
            );
            break;
          case "multi": {
            const chosen = new Set(text.split(",").filter(Boolean));
            control = (
              <div id={id} role="group" aria-describedby={described} className="flex flex-wrap gap-1.5">
                {spec.options.map((option) => {
                  const key = typeof option.value === "string" ? option.value : option.key;
                  const on = chosen.has(key);
                  return (
                    <button
                      key={option.key}
                      type="button"
                      aria-pressed={on}
                      disabled={disabled}
                      onClick={() => {
                        const next = new Set(chosen);
                        if (on) next.delete(key);
                        else next.add(key);
                        set(spec.options.map((o) => (typeof o.value === "string" ? o.value : o.key)).filter((v) => next.has(v)).join(","));
                      }}
                      className={`h-9 rounded-xs border px-3 font-mono text-xs transition-colors disabled:opacity-40 ${
                        on ? "border-amber-dim bg-panel-700 text-amber" : "border-hairline bg-panel-950 text-ink-faint hover:text-ink-dim"
                      }`}
                    >
                      {option.label}
                    </button>
                  );
                })}
              </div>
            );
            break;
          }
          case "json":
            control = (
              <textarea
                id={id}
                disabled={disabled}
                aria-describedby={described}
                aria-invalid={error !== undefined || undefined}
                rows={3}
                spellCheck={false}
                value={text}
                onChange={(e) => { set(e.target.value); }}
                className={`${inputClass} h-auto py-2 text-xs`}
              />
            );
            break;
          default:
            control = (
              <TextInput
                {...common}
                value={text}
                inputMode={spec.kind === "integer" ? "numeric" : spec.kind === "number" ? "decimal" : undefined}
                placeholder={spec.nullable ? "Default" : undefined}
                spellCheck={false}
                autoCapitalize="off"
                onChange={(e) => { set(e.target.value); }}
              />
            );
        }
        return (
          <Field key={spec.name} label={spec.label} htmlFor={id} error={error} hint={hintFor(spec)} className={spec.kind === "json" ? "sm:col-span-2" : ""}>
            {control}
          </Field>
        );
  }
}
