import { useRef, useState } from "react";
import { artworkUrl } from "../lib/artwork";
import { ArtPreview } from "./ArtStudio";
import type { FormValue, FormValues } from "../lib/schemaForm";
import { scenes, type CityScene } from "../lib/city";
import { Field, Select } from "./ui";

function illustration(scene: CityScene, count = 1) {
  return `/api/targets/panorama/preview/${scene}?panels=${count}`;
}

/** Sample art from the actual renderer, with the panel boundaries marked. */
export function ScenePreview({ scene, count = 1 }: { readonly scene: CityScene; readonly count?: number }) {
  const name = scenes[scene] + " illustration" + (count > 1 ? ` across ${count} displays` : "");
  return (
    <div className="relative overflow-hidden rounded-sm border border-hairline bg-black">
      <img key={scene} alt={name} width={160 * count} height={90} src={illustration(scene, count)}
        className="block w-full [image-rendering:pixelated]" />
      {Array.from({ length: count - 1 }, (_, i) =>
        <div key={i} className="absolute inset-y-0 w-0.5 bg-black" style={{ left: `${100 * (i + 1) / count}%` }} />)}
    </div>
  );
}

export function ScenePicker({ values, onChange, disabled, error }: {
  readonly values: FormValues;
  readonly onChange: (name: string, value: FormValue) => void;
  readonly disabled: boolean;
  readonly error: string | undefined;
}) {
  const [open, setOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const ids = Object.keys(scenes) as CityScene[];
  const selected = ids.find(id => JSON.stringify(id) === values.scene) ?? "skyline";
  const choose = (id: string) => {
    onChange("scene", JSON.stringify(id));
    if (open) toggle.current?.focus();
    setOpen(false);
  };
  return (
    <div>
      <div className="grid items-center gap-3 sm:grid-cols-2">
        <ArtPreview title={scenes[selected]+" illustration"} url={artworkUrl("/api/studio/worlds/"+selected, values, ["lighting","layer","atmosphere"])} />
        <div className="flex min-w-0 flex-col gap-2">
          <Field label="Scene" htmlFor="living-scene" error={error}>
            <Select id="living-scene" value={selected} disabled={disabled} onChange={e => { choose(e.target.value); }}>
              {Object.entries(scenes).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </Select>
          </Field>
          <button type="button" ref={toggle} disabled={disabled} aria-expanded={open}
            className="min-h-10 rounded-sm border border-hairline-strong bg-panel-800 text-sm font-medium text-amber hover:border-amber"
            onClick={() => { setOpen(!open); }}>
            {open ? "Close gallery" : "Browse scenes"}
          </button>
        </div>
      </div>
      <p className="mt-2 text-xs leading-relaxed text-ink-faint">Local lighting follows your time zone. Samples use fixed lighting. E-paper holds a still image.</p>
      {open && (
        <div role="group" aria-label="Scene gallery" className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3">
          {ids.map(id => (
            <button type="button" key={id} disabled={disabled} aria-pressed={selected === id} onClick={() => { choose(id); }}
              className="overflow-hidden rounded-sm border border-hairline-strong bg-panel-850 text-left text-ink-dim hover:border-amber aria-pressed:border-amber aria-pressed:text-amber">
              <img alt="" src={illustration(id)} width="160" height="90" className="w-full [image-rendering:pixelated]" />
              <span className="block px-2 py-2 text-xs font-medium">{scenes[id]}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
