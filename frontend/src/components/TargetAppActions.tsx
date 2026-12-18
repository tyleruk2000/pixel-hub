import { useState } from "react";
import type { AppActionInfo, AppInfo, DisplayTarget, TargetActions } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useResource } from "../hooks/useResource";
import { actionGlyph, offeredActions } from "../lib/actions";
import { Button, Notice } from "./ui";

interface Props {
  readonly target: DisplayTarget;
  readonly app: AppInfo;
}

/** Always ask the saved instance which actions are available. Catalogue state is shared. */
export function TargetAppActions({ target, app }: Props) {
  if (!app.enabled || !app.actions?.length) return null;
  const custom = target.configured_apps.includes(app.id);
  return <Controls key={`${target.id}:${app.id}:${custom}`} target={target} app={app} />;
}

function Controls({ target, app }: Props) {
  const { api } = useApi();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  // This reads only availability. Starting an app or invoking an import requires a click.
  const { resource, set, reload } = useResource(
    () => api.targetActions(target.id, app.id),
    `actions:${target.id}:${app.id}`,
    5000,
  );

  const run = async (action: AppActionInfo, controls: TargetActions) => {
    if (controls.inherited && !window.confirm(
      `Run “${action.label}” for shared ${app.manifest.name}? This affects ${target.name} and every other display using this app’s shared settings.`,
    )) return;
    setBusy(action.id);
    setError(null);
    try {
      set(await api.runTargetAction(target.id, app.id, action.id, controls.revision, controls.inherited));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      reload();
    } finally {
      setBusy(null);
    }
  };

  if (resource.error) return <Notice tone="error">{resource.error.message}</Notice>;
  const controls = resource.data;
  if (!controls) return null;
  const available = offeredActions({ enabled: app.enabled, actions: controls.actions });
  return (
    <div role="group" aria-label={`${app.manifest.name} controls for ${target.name}`} className="flex min-w-0 flex-col gap-2">
      <p className="break-words text-xs leading-relaxed text-ink-dim">
        <span className="font-medium text-ink">{app.manifest.name}</span>
        {controls.inherited ? " · Shared controls affect all displays using this app’s defaults." : ` · Only ${target.name}`}
      </p>
      <div className="flex flex-wrap gap-2">
        {available.map((action, index) => {
          const glyph = actionGlyph(action.icon);
          return (
            <Button
              key={action.id}
              variant={index === 0 ? "primary" : "default"}
              busy={busy === action.id}
              disabled={busy !== null}
              onClick={() => { void run(action, controls); }}
            >
              {glyph && <span aria-hidden="true">{glyph}</span>}
              {action.label}
            </Button>
          );
        })}
        {available.length === 0 && <span className="text-xs text-ink-faint">No actions available right now.</span>}
      </div>
      {error && <p role="alert" className="text-xs text-red">{error}</p>}
    </div>
  );
}
