/** Watch a topic pattern and see the latest message per topic (for building tiles). */

import { useEffect, useState } from "react";
import type { Inspector } from "../../api/integrations";
import { useApi } from "../../hooks/useApi";
import { useNow } from "../../hooks/useNow";
import { ago, errorText } from "../../lib/integrations";
import { Button, Notice, TextInput } from "../ui";

const POLL_MS = 2000;

export function TopicInspector() {
  const { api } = useApi();
  const [pattern, setPattern] = useState("#");
  const [state, setState] = useState<Inspector | null>(null);
  const [error, setError] = useState<string | null>(null);
  const now = useNow(1000);
  const watching = state?.pattern ?? null;

  useEffect(() => {
    if (watching === null) return;
    let cancelled = false;
    const id = window.setInterval(() => {
      if (document.visibilityState !== "visible") return;
      api.inspector().then(
        (next) => {
          if (!cancelled) setState(next);
        },
        () => undefined,
      );
    }, POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [api, watching]);

  const start = () => {
    setError(null);
    api.startInspector(pattern.trim()).then(setState, (e: unknown) => {
      setError(errorText(e));
    });
  };

  const stop = () => {
    api.stopInspector().then(
      () => {
        setState(null);
      },
      () => undefined,
    );
  };

  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs leading-relaxed text-ink-faint">
        Subscribe to a pattern (<code className="font-mono">+</code> one level, <code className="font-mono">#</code> the rest) and see the newest
        message on each topic, up to 50. It stops two minutes after you leave.
      </p>
      <div className="flex gap-2">
        <TextInput
          aria-label="Topic pattern"
          value={pattern}
          spellCheck={false}
          autoCapitalize="off"
          placeholder="N/+/system/0/#"
          onChange={(e) => {
            setPattern(e.target.value);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              start();
            }
          }}
        />
        <Button onClick={start} disabled={!pattern.trim()}>
          Watch
        </Button>
        {watching !== null && (
          <Button variant="ghost" onClick={stop}>
            Stop
          </Button>
        )}
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {state && (
        <div className="overflow-hidden rounded-xs border border-hairline">
          <p className="flex items-center justify-between border-b border-hairline bg-panel-900 px-3 py-1.5 font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-faint">
            <span>Watching {state.pattern}</span>
            <span>{state.messages.length} topic(s)</span>
          </p>
          {state.messages.length === 0 ? (
            <p className="px-3 py-4 text-sm text-ink-faint">Nothing yet. Messages appear as they are published.</p>
          ) : (
            <ul className="max-h-80 divide-y divide-hairline overflow-y-auto bg-panel-950">
              {state.messages.map((m) => (
                <li key={m.topic} className="px-3 py-2">
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="min-w-0 break-all font-mono text-[11.5px] text-amber">{m.topic}</span>
                    <span className="shrink-0 font-mono text-[10.5px] text-ink-faint">
                      {m.retained ? "retained · " : ""}
                      {ago(m.received_at, now)}
                    </span>
                  </div>
                  <p className="mt-0.5 break-all font-mono text-[11.5px] text-ink-dim">{m.payload}</p>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
