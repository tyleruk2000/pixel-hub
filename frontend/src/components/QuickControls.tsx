import { useState } from "react";
import type { AppInfo, Automation, DisplayTarget } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useLinkHandler } from "../hooks/useLocation";
import { useScreens } from "../hooks/useScreens";
import { Button, Notice, Panel, Select } from "./ui";

export function QuickBrightness({ target, automation, onSaved }: {
  readonly target?: DisplayTarget;
  readonly automation: Automation | null;
  readonly onSaved?: () => void;
}) {
  const { api } = useApi();
  const { updated } = useScreens();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (target && !target.capabilities.brightness_control) return null;
  const level = target ? target.effective.brightness : automation?.status.brightness;
  const auto = target?.settings.brightness === null;
  const scheduled = !target && automation && (automation.settings.brightness.enabled ||
    (automation.status.night && automation.settings.night.brightness !== null));

  const save = async (brightness: number | null) => {
    setBusy(true);
    setError(null);
    try {
      // Read before merging: preserve other controls changed since the last poll.
      if (target) {
        const { settings } = await api.target(target.id);
        updated(await api.putTarget(target.id, { settings: { ...settings, brightness } }));
      } else if (brightness !== null) {
        await api.putDisplaySettings({ ...await api.displaySettings(), brightness });
        onSaved?.();
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };

  return <fieldset className="mb-3 min-w-0 border-b border-hairline pb-3" disabled={busy}>
    <legend className="mb-2 flex w-full items-center justify-between text-sm text-ink-dim">
      Brightness
      <span className="font-mono text-xs text-amber" aria-live="polite">
        {auto && "Following main · "}{level == null ? "--" : `${level}%`}
      </span>
    </legend>
    {scheduled ? <p className="text-xs text-ink-dim">Controlled by Automation. <a href="/automation" className="text-amber">Edit schedule →</a></p> :
      <div className="flex gap-1.5">
        {(target ? [null, 15, 40, 75, 100] : [15, 40, 75, 100]).map((value) => {
          const pressed = value === null ? auto : !auto && level === value;
          return <button type="button" key={value ?? "auto"} aria-pressed={pressed}
            className={`h-11 min-w-0 flex-1 rounded-xs border font-mono text-xs disabled:opacity-60 ${pressed
              ? "border-amber-dim bg-amber/10 text-amber" : "border-hairline bg-panel-800 text-ink-dim hover:border-hairline-strong hover:text-ink"}`}
            onClick={() => { void save(value); }}>
            {value === null ? "Auto" : `${value}%`}
          </button>;
        })}
      </div>}
    {error && <Notice tone="error" className="mt-2">{error}</Notice>}
  </fieldset>;
}

export function TargetQuickControls({ target, apps, automation }: {
  readonly target: DisplayTarget;
  readonly apps: AppInfo[] | null;
  readonly automation: Automation | null;
}) {
  const onLink = useLinkHandler();
  const { targets } = useScreens();
  const plan = target.assignment;
  const editable = plan.kind === "app" || plan.kind === "main";
  const current = plan.kind === "app" ? plan.app : "";

  return <Panel id="quick-controls" title="Quick controls" bodyClassName="p-3">
    {targets.resource.error || target.status === "revoked" || target.status === "pending"
      ? <Notice tone="warn">This screen is unavailable.</Notice>
      : <>
        {(target.status === "offline" || target.status === "sleeping") &&
          <p className="mb-3 text-sm text-amber">Changes take effect when this screen reconnects.</p>}
        <QuickBrightness target={target} automation={automation} />
        {editable
          ? <ContentPicker key={current} target={target} current={current} apps={apps} />
          : <a href={plan.kind === "weekly" ? "/automation" : `/devices/${target.id}`} onClick={onLink}
              className="flex min-h-11 items-center text-sm text-amber hover:underline">
              {plan.kind === "weekly" ? "Edit weekly schedule" : "Manage playlist"} →
            </a>}
      </>}
  </Panel>;
}

function ContentPicker({ target, apps, current }: {
  readonly target: DisplayTarget;
  readonly apps: AppInfo[] | null;
  readonly current: string;
}) {
  const { api } = useApi();
  const { updated, targets } = useScreens();
  const [choice, setChoice] = useState(current);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const choices = apps?.filter((app) => app.enabled && (target.available_apps?.includes(app.id) ?? app.renderable)) ?? [];
  const unavailable = choice !== "" && !choices.some((app) => app.id === choice);
  const save = async () => {
    if (target.assignment.kind !== "app" && target.assignment.kind !== "main") return;
    setBusy(true);
    setError(null);
    try {
      updated(await api.putTarget(target.id, {
        assignment: choice === "" ? { kind: "main" } : { kind: "app", app: choice },
        expected_assignment: target.assignment,
      }));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      targets.reload();
    } finally {
      setBusy(false);
    }
  };
  return <fieldset className="flex min-w-0 flex-col gap-2" disabled={busy}>
    <label htmlFor="quick-content" className="text-sm text-ink-dim">Display content</label>
    <div className="flex gap-2">
      <Select id="quick-content" value={choice} onChange={(event) => { setChoice(event.target.value); }}>
        <option value="">Follow main</option>
        {unavailable && <option disabled value={choice}>{choice}</option>}
        {choices.map((app) => <option key={app.id} value={app.id}>{app.manifest.name}</option>)}
      </Select>
      <Button variant="primary" disabled={choice === current || unavailable}
        busy={busy} onClick={() => { void save(); }}>Apply</Button>
    </div>
    <p className="text-xs text-ink-faint">A single app stays on this screen until you change it.</p>
    {error && <Notice tone="error">{error}</Notice>}
  </fieldset>;
}
