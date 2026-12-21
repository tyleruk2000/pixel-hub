import type { DisplayCapabilities, DisplayTarget, InputBinding, OperatorEvent, TargetSettings } from "../api/types";
import { PanelButton } from "./panel";
import { Field, Select, Toggle } from "./ui";

const actions: Record<InputBinding, string> = {
  select: "Select",
  back: "Back",
  next: "Next",
  previous: "Previous",
  home: "Home",
  refresh: "Refresh",
  ignore: "Ignore",
};
const defaults: Record<string, InputBinding> = {
  tap: "select", long_press: "back", swipe_left: "next", swipe_right: "previous",
  up: "previous", left: "previous", right: "next", down: "next",
  confirm: "select", menu: "home", back: "back",
};
const directions = ["swipe_left", "swipe_right", "swipe_up", "swipe_down"];

function label(source: string): string {
  return source.charAt(0).toUpperCase() + source.slice(1).replace("_", " ");
}

/** Bindings are drafts alongside this display's settings. The live preview uses saved bindings. */
export function InputControls({ capabilities, settings, patch }: {
  readonly capabilities: DisplayCapabilities;
  readonly settings: TargetSettings;
  readonly patch: (settings: Partial<TargetSettings>) => void;
}) {
  const sources = capabilities.touch?.gestures.flatMap((name) => name === "swipe" ? directions : [name]) ?? [];
  const buttons = capabilities.buttons;
  if (!sources.length && !buttons.length) return null;
  const bindings = settings.input_bindings ?? {};
  const update = (source: string, action: string) => {
    const next = Object.fromEntries(Object.entries(bindings).filter(([id]) => id !== source));
    if (action) next[source] = action as InputBinding;
    patch({ input_bindings: next });
  };
  return (
    <details className="border-t border-hairline pt-3">
      <summary className="cursor-pointer font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">Touch and buttons</summary>
      <div className="mt-3 flex flex-col gap-3">
        <div className="flex items-center justify-between gap-3 text-sm text-ink">
          <span>Pass input to apps</span>
          <Toggle checked={settings.accept_input} label="Pass input to apps" onChange={(value) => { patch({ accept_input: value }); }} />
        </div>
        {settings.accept_input && (
          <>
            <p className="text-xs leading-relaxed text-ink-dim">Choose what each control sends to this display. Next and Previous also step through a playlist. Available actions depend on the current app.</p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {[...sources, ...buttons].map((source) => (
                <Field key={source} label={buttons.includes(source) ? `${label(source)} button` : label(source)} htmlFor={`binding-${source}`}>
                  <Select id={`binding-${source}`} value={bindings[source] ?? ""} onChange={(e) => { update(source, e.target.value); }}>
                    <option value="">Default · {actions[defaults[source] ?? "ignore"]}</option>
                    {Object.entries(actions).map(([id, title]) => <option key={id} value={id}>{title}</option>)}
                  </Select>
                </Field>
              ))}
            </div>
            {Object.keys(bindings).length > 0 && (
              <div><PanelButton onClick={() => { patch({ input_bindings: {} }); }}>Restore input defaults</PanelButton></div>
            )}
          </>
        )}
      </div>
    </details>
  );
}

export function PreviewControls({ target, send, result }: {
  readonly target: DisplayTarget;
  readonly send: (event: OperatorEvent) => void;
  readonly result: string;
}) {
  const { touch, buttons } = target.capabilities;
  if (!touch && !buttons.length) return null;
  if (!target.settings.accept_input) return <span>Input off</span>;
  return (
    <div className="flex w-full flex-wrap items-center gap-2">
      {touch && <span className="text-amber">Touch the screen to send input</span>}
      {buttons.map((button) => (
        <PanelButton key={button} aria-label={`Press ${button}`} onClick={() => { send({ kind: "button", button }); }}>
          {label(button)}
        </PanelButton>
      ))}
      <span role="status" className="text-ink-dim">{result}</span>
    </div>
  );
}
