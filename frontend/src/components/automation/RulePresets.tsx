import { useState } from "react";
import type { AutomationSettings, ScheduleRule } from "../../api/types";
import { MAX_RULES, targetLabel } from "../../lib/automation/form";
import { describeDays } from "../../lib/automation/timeline";
import { Button, Select } from "../ui";

export function RulePresets({ settings, name, add, remove }: {
  readonly settings: AutomationSettings;
  readonly name: (app: string) => string;
  readonly add: (rule: ScheduleRule) => void;
  readonly remove: ((index: number) => void) | null;
}) {
  const [selection, setSelection] = useState("");
  const presets = settings.presets ?? [];
  const index = Math.max(0, presets.findIndex(rule => rule.id === selection));
  const selected = presets[index];
  if (!selected) return null;
  return (
    <div className="mb-4 flex min-w-0 flex-wrap items-center gap-2 border-y border-hairline bg-panel-950/50 px-4 py-3">
      <span className="label-engraved">Shared presets</span>
      <div className="min-w-0 flex-1 basis-full sm:basis-52">
        <Select aria-label="Shared preset" value={selected.id} onChange={e => { setSelection(e.target.value); }}>
          {presets.map(preset => <option key={preset.id} value={preset.id}>{preset.name} · {describeDays(preset.days)} · {preset.start}–{preset.end} · {targetLabel(preset.target, settings, name)}</option>)}
        </Select>
      </div>
      <Button size="sm" disabled={settings.rules.length >= MAX_RULES} onClick={() => { add(selected); }}>Use preset</Button>
      {remove && <Button size="sm" variant="ghost" onClick={() => { remove(index); }}>Remove preset</Button>}
      <p className="basis-full text-xs text-ink-dim">Adds an independent copy. {remove ? "Save and apply to share preset changes with all screens." : "Manage shared presets on the main display."}</p>
    </div>
  );
}
