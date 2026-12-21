import { useId, useState } from "react";
import { Button, Field, Select } from "../../components/ui";
import { MAX_STACK_CHILDREN, SYSTEM_SOURCE, type Widget, type WidgetContent } from "../../dashboard/model";
import { CATEGORIES, WIDGETS, defaultApp, editorName, paletteSpec } from "../../dashboard/widgets/catalogue";
import { WidgetFields, type AppChoice } from "./WidgetFields";

interface StackEditorProps {
  readonly widget: Widget;
  readonly apps: readonly AppChoice[];
  readonly stateOf: (app: string) => unknown;
  readonly onChange: (id: string, change: (widget: Widget) => Widget, key: string | null) => void;
}

export function StackEditor({ widget, apps, stateOf, onChange }: StackEditorProps) {
  const pickerId = useId();
  const [kind, setKind] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const children = widget.children ?? [];
  const selected = children.find((child) => child.id === selectedId);
  const installed = apps.map(({ id }) => id);
  const available = WIDGETS.filter((spec) => spec.type !== "stack" && (
    spec.binding.kind !== "fixed" || spec.binding.app === SYSTEM_SOURCE || installed.includes(spec.binding.app)
  ));
  const full = children.length >= MAX_STACK_CHILDREN;

  const changeChildren = (next: readonly WidgetContent[], key: string | null = null) => {
    onChange(widget.id, (w) => ({ ...w, children: next }), key);
  };
  const addChild = () => {
    const spec = kind.startsWith("app:") && installed.includes(kind.slice(4))
      ? paletteSpec(kind) : available.find((item) => item.type === kind);
    if (!spec || full) return;
    const taken = new Set(children.map((child) => child.id));
    let index = 1;
    while (taken.has(`w${index}`)) index += 1;
    const id = `w${index}`;
    changeChildren([...children, { id, type: spec.type, app: defaultApp(spec, installed), options: spec.defaults }]);
    setSelectedId(id);
    setKind("");
  };
  const moveChild = (from: number, direction: -1 | 1) => {
    const next = [...children];
    const child = next[from];
    const neighbour = next[from + direction];
    if (child && neighbour) {
      next[from] = neighbour;
      next[from + direction] = child;
      changeChildren(next);
    }
  };

  return (
    <fieldset className="grid gap-3">
      <legend className="label-engraved mb-2 text-ink-faint">Stack widgets</legend>
      {children.length > 0 && (
        <ol className="grid gap-1" aria-label="Stack widgets">
          {children.map((child, index) => {
            const name = editorName(child, apps);
            return (
              <li key={child.id} className="grid min-w-0 grid-cols-[minmax(0,1fr)_auto_auto_auto] gap-1">
                <Button
                  size="sm"
                  variant={selectedId === child.id ? "primary" : "default"}
                  className="min-w-0 justify-start"
                  aria-label={`Edit ${name}`}
                  aria-pressed={selectedId === child.id}
                  onClick={() => { setSelectedId(child.id); }}
                >
                  <span className="truncate">{name}</span>
                </Button>
                <Button size="sm" className="px-2" aria-label={`Move ${name} earlier`} disabled={index === 0} onClick={() => { moveChild(index, -1); }}>↑</Button>
                <Button size="sm" className="px-2" aria-label={`Move ${name} later`} disabled={index === children.length - 1} onClick={() => { moveChild(index, 1); }}>↓</Button>
                <Button
                  size="sm"
                  className="px-2"
                  aria-label={`Remove ${name}`}
                  onClick={() => { changeChildren(children.filter((item) => item.id !== child.id)); }}
                >
                  ×
                </Button>
              </li>
            );
          })}
        </ol>
      )}
      <div className="grid gap-1">
        <Field label="Child widget type" htmlFor={pickerId} hint={full ? `A stack holds up to ${MAX_STACK_CHILDREN} widgets.` : undefined}>
          <Select id={pickerId} value={kind} disabled={full} onChange={(event) => { setKind(event.target.value); }}>
            <option value="">Choose a widget</option>
            <optgroup label="App screens">
              {apps.map((app) => <option key={app.id} value={`app:${app.id}`}>{app.name} screen</option>)}
            </optgroup>
            {CATEGORIES.map((category) => {
              const group = available.filter((spec) => spec.category === category);
              return group.length ? (
                <optgroup key={category} label={category}>
                  {group.map((spec) => <option key={spec.type} value={spec.type}>{spec.name}</option>)}
                </optgroup>
              ) : null;
            })}
          </Select>
        </Field>
        <Button size="sm" disabled={full || !kind} onClick={addChild}>Add child widget</Button>
      </div>
      {selected && (
        <div className="grid gap-3 border-t border-hairline pt-3">
          <WidgetFields
            key={selected.id}
            widget={selected}
            titleLabel="Child title"
            apps={apps}
            stateOf={stateOf}
            onChange={(change, key) => {
              changeChildren(children.map((child) => child.id === selected.id ? change(child) : child), `${widget.id}:child:${selected.id}:${key}`);
            }}
          />
        </div>
      )}
    </fieldset>
  );
}
