import { useState } from "react";
import type { GeneralSettings, ScheduleRule } from "../api/types";
import { Button, Field, Loading, Notice, Select } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useResource } from "../hooks/useResource";

const SLOTS = [
  { name: "Morning", start: "06:00", end: "10:00", id: "starter-morning" },
  { name: "Evening", start: "18:00", end: "22:00", id: "starter-evening" },
] as const;

export function StarterSchedule({ location, onBack, onDone }: {
  readonly location: GeneralSettings["location"];
  readonly onBack: () => void;
  readonly onDone: () => void;
}) {
  const { api } = useApi();
  const { resource, reload } = useResource(() => Promise.all([api.apps(), api.automation()]), "starter");
  const [choices, setChoices] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [apps, automation] = resource.data ?? [];
  const located = location.latitude !== null && location.longitude !== null;
  const suggested = [...(located ? ["sun_moon"] : []), "time_progress", "word_clock", "animations", "world_clocks", "clock"];
  const options = suggested.flatMap((id) => apps?.filter((app) => app.id === id && app.enabled && app.renderable) ?? []);
  const settings = automation?.settings;
  const fallback = settings?.default;
  const between = fallback?.kind === "app" ? apps?.find((app) => app.id === fallback.app)?.manifest.name
    : settings?.playlists.find((item) => item.id === fallback?.playlist)?.name;
  const rules: ScheduleRule[] = SLOTS.map((slot, index) => ({
    ...slot,
    enabled: true,
    days: ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    target: { kind: "app", app: choices[slot.id] ?? options[index]?.id ?? "" },
  }));

  const apply = async () => {
    setBusy(true);
    setError(null);
    try {
      // Someone else may have edited the hub while this screen was open.
      const current = await api.automation();
      if (current.settings.rules.length) {
        reload();
        return;
      }
      await api.putAutomation({ ...current.settings, rules });
      onDone();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };

  return (
    <fieldset disabled={busy} className="flex min-w-0 flex-col gap-4">
      {resource.error ? <Notice tone="error">{resource.error.message} <Button onClick={reload}>Retry</Button></Notice>
        : !automation || !settings ? <Loading label="Checking available apps" />
        : settings.rules.length ? <Notice>There’s already a schedule. You can edit it in Automation.</Notice>
        : options.length < 2 ? <Notice>Enable more apps in Applications to make a schedule.</Notice>
        : <>
          <p className="text-sm leading-relaxed text-ink-dim">
            Every day in <strong className="font-medium text-ink">{automation.timezone}</strong>. The main display and screens following it will use these apps.
          </p>
          <div aria-hidden="true" className="grid h-2 grid-cols-[6fr_4fr_8fr_4fr_2fr] gap-0.5">
            <span className="bg-panel-700" /><span className="bg-amber" /><span className="bg-panel-700" /><span className="bg-violet" /><span className="bg-panel-700" />
          </div>
          {rules.map((slot) => {
            const value = slot.target.kind === "app" ? slot.target.app : "";
            const selected = options.find((item) => item.id === value);
            return <div key={slot.id} className={`border-l-2 pl-3 ${slot.name === "Morning" ? "border-amber" : "border-violet"}`}>
              <Field htmlFor={slot.id} label={`${slot.name} app · ${slot.start}–${slot.end}`} hint={selected?.manifest.description}>
                <Select id={slot.id} value={value} onChange={(event) => { setChoices({ ...choices, [slot.id]: event.target.value }); }}>
                  {options.map((app) => <option key={app.id} value={app.id}>{app.manifest.name}</option>)}
                </Select>
              </Field>
            </div>;
          })}
          <p className="text-sm text-ink-dim">Between these times · {between ?? "Current default"}. Edit times and days later in Automation.</p>
          {error && <Notice tone="error">{error}</Notice>}
          <Button variant="primary" busy={busy} onClick={() => { void apply(); }}>Apply schedule</Button>
        </>}
      <div className="flex flex-wrap justify-between gap-1">
        <Button onClick={onBack}>Back</Button>
        <Button variant="ghost" onClick={onDone}>Skip schedule</Button>
      </div>
    </fieldset>
  );
}
