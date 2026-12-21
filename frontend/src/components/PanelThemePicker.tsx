import type { PanelTheme } from "../api/types";
import { Field, Select } from "./ui";

const palettes: Record<PanelTheme, [string, string]> = {
  instrument: ["Instrument", "#dcdcdc"],
  amber: ["Amber terminal", "#ffb538"],
  blueprint: ["Blueprint", "#78d6ff"],
  midnight: ["Midnight", "#c7adff"],
  mint: ["Green phosphor", "#6effbd"],
};

export function PanelThemePicker({ value, onChange, main = false }: {
  readonly value: PanelTheme | null;
  readonly onChange: (value: PanelTheme | null) => void;
  readonly main?: boolean;
}) {
  return (
    <Field label="Display theme" htmlFor="panel-theme" hint={main
      ? "Also applies to colour displays set to follow this theme. Alerts and test patterns keep their colours."
      : "Choose a separate palette for this screen or follow the main display."}>
      <div className="flex items-center gap-3">
        <Select id="panel-theme" value={value ?? ""} onChange={(e) => { onChange((e.target.value || null) as PanelTheme | null); }}>
          {!main && <option value="">Follow main theme</option>}
          {Object.entries(palettes).map(([id, [label]]) => <option key={id} value={id}>{label}</option>)}
        </Select>
        {value && <span aria-hidden className="rounded-xs border border-hairline bg-black px-3 py-2 font-mono text-lg font-semibold" style={{ color: palettes[value][1] }}>12:45</span>}
      </div>
    </Field>
  );
}
