import { useState } from "react";
import type { AppInfo } from "../api/types";
import { useApi } from "../hooks/useApi";
import { actionGlyph, afterAction, offeredActions } from "../lib/actions";
import { Button } from "./ui";

/** Buttons for an app's actions (Start, Pause…); renders nothing if it offers none now. */
export function AppActions({
  app,
  onChange,
  size = "md",
}: {
  readonly app: AppInfo;
  readonly onChange: (app: AppInfo) => void;
  readonly size?: "sm" | "md";
}) {
  const { api } = useApi();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const offered = offeredActions(app);
  if (offered.length === 0 && error === null) return null;

  const run = (id: string) => {
    setBusy(id);
    setError(null);
    api
      .runAction(app.id, id)
      .then((result) => {
        onChange(afterAction(app, result));
      })
      .catch((e: unknown) => {
        setError(e instanceof Error ? e.message : String(e));
        api.app(app.id).then(onChange, () => undefined);
      })
      .finally(() => {
        setBusy(null);
      });
  };

  return (
    <div className="flex flex-col gap-2">
      <div role="group" aria-label={`${app.manifest.name} controls`} className="flex flex-wrap gap-2">
        {offered.map((action, index) => {
          const glyph = actionGlyph(action.icon);
          return (
            <Button key={action.id} size={size} variant={index === 0 ? "primary" : "default"} busy={busy === action.id} disabled={busy !== null && busy !== action.id} onClick={() => { run(action.id); }}>
              {glyph && <span aria-hidden="true" className="text-[0.95em] leading-none">{glyph}</span>}
              {action.label}
            </Button>
          );
        })}
      </div>
      {error && (
        <p role="alert" className="text-xs text-red">
          {error}
        </p>
      )}
    </div>
  );
}
