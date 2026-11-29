import { useState } from "react";
import { ApiError } from "../../api/client";
import type { AppInfo, EventOutcome, EventResult } from "../../api/types";
import { useApi } from "../../hooks/useApi";
import { Button, Field, Notice, Panel, Select, TextInput } from "../ui";
import { PrioritySwitch } from "./TriggersPanel";

const OUTCOME: Readonly<Record<EventOutcome, { tone: "ok" | "warn" | "info"; text: string }>> = {
  shown: { tone: "ok", text: "On the display now." },
  announced: { tone: "ok", text: "Announced on the current screen; it switches when the countdown ends." },
  cleared: { tone: "ok", text: "A clear: it ended what it matched." },
  stayed: { tone: "info", text: "Ignored: someone chose Stay for this one." },
  queued: { tone: "info", text: "Queued behind something at least as important." },
  extended: { tone: "ok", text: "A repeat: the interruption showing it was extended." },
  debounced: { tone: "warn", text: "Dropped as a repeat (debounce window)." },
  cooldown: { tone: "warn", text: "Dropped: the trigger is cooling down." },
  quiet: { tone: "warn", text: "Dropped: night mode keeps this trigger quiet." },
  unmatched: { tone: "warn", text: "No trigger matches it; it was only logged. Add or widen a trigger." },
  dropped: { tone: "warn", text: "Dropped: the queue is full or it would expire before its turn." },
};

/** Raise an event as an app would (POST /api/events) to try the saved triggers. */
export function TestEventPanel({ apps, dirty, onSent }: { readonly apps: readonly AppInfo[]; readonly dirty: boolean; readonly onSent: () => void }) {
  const { api } = useApi();
  const [source, setSource] = useState("api");
  const [kind, setKind] = useState("test");
  const [title, setTitle] = useState("Test alert");
  const [detail, setDetail] = useState("Sent from the Automation page");
  const [priority, setPriority] = useState(75);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<EventResult | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [failure, setFailure] = useState<string | null>(null);

  const send = () => {
    setBusy(true);
    setFailure(null);
    api
      .sendEvent({ source, kind, title, detail: detail || null, priority, hold_s: null })
      .then(
        (r) => {
          setResult(r);
          setErrors({});
          onSent();
        },
        (e: unknown) => {
          setResult(null);
          if (e instanceof ApiError) setErrors({ ...e.fieldErrors });
          setFailure(e instanceof Error ? e.message : String(e));
        },
      )
      .finally(() => {
        setBusy(false);
      });
  };

  const outcome = result ? OUTCOME[result.outcome] : null;
  return (
    <Panel title="Send a test event" id="test-event">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Source" htmlFor="te-source" error={errors.source}>
          <Select id="te-source" value={source} onChange={(e) => { setSource(e.target.value); }}>
            <option value="api">api</option>
            {apps.map((a) => <option key={a.id} value={a.id}>{a.manifest.name}</option>)}
          </Select>
        </Field>
        <Field label="Kind" htmlFor="te-kind" error={errors.kind}>
          <TextInput id="te-kind" value={kind} invalid={Boolean(errors.kind)} onChange={(e) => { setKind(e.target.value); }} />
        </Field>
        <Field label="Title" htmlFor="te-title" error={errors.title} className="sm:col-span-2">
          <TextInput id="te-title" value={title} maxLength={48} invalid={Boolean(errors.title)} onChange={(e) => { setTitle(e.target.value); }} />
        </Field>
        <Field label="Detail" htmlFor="te-detail" error={errors.detail} className="sm:col-span-2">
          <TextInput id="te-detail" value={detail} maxLength={96} invalid={Boolean(errors.detail)} onChange={(e) => { setDetail(e.target.value); }} />
        </Field>
        <div className="flex flex-col gap-1.5 sm:col-span-2">
          <span className="font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">Priority</span>
          <PrioritySwitch label="Test event priority" value={priority} onChange={setPriority} />
        </div>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <Button variant="primary" busy={busy} onClick={send}>
          Send event
        </Button>
        {dirty && <span className="text-xs text-amber">Uses the saved triggers: save your changes first.</span>}
      </div>
      {outcome && result && (
        <Notice tone={outcome.tone} className="mt-3">
          <span className="font-mono text-[11px] uppercase tracking-[0.12em]">{result.outcome}</span> · {outcome.text}
        </Notice>
      )}
      {failure && <Notice tone="error" className="mt-3">{failure}</Notice>}
    </Panel>
  );
}
