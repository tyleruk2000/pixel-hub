/** Settings → Custom sources: HTTP JSON, RSS/Atom, webhooks, push keys and local files. */

import { useState, type ReactNode, type SyntheticEvent } from "react";
import { ApiError } from "../../api/client";
import type { CustomSource, Header, Preview, SourceKind, SourcesOverview } from "../../api/integrations";
import { useApi } from "../../hooks/useApi";
import { useNow } from "../../hooks/useNow";
import { useResource } from "../../hooks/useResource";
import { MAX_SOURCES, ago, curlExample, isPrivateHost, newSource, pushExample, removeAt, replaceAt, webhookUrl, errorText } from "../../lib/integrations";
import { Button, CopyField, Field, Loading, Notice, Panel, Select, TextInput } from "../ui";
import { OpmlImport } from "./OpmlImport";
import { SwitchRow } from "./common";

const KIND_NAMES: Readonly<Record<SourceKind, string>> = {
  push: "Push key",
  webhook: "Webhook",
  http: "HTTP JSON",
  rss: "RSS or Atom feed",
  file: "Local file",
};

type SourceMessage = { tone: "ok" | "error"; text: string } | null;

export function CustomSourcesPanel() {
  const { api } = useApi();
  const { resource, set } = useResource<SourcesOverview>(() => api.sources(), "sources", 15000);
  const data = resource.data;
  // A save remounts the editor with normalized sources. Keep its confirmation and one-time tokens.
  const [message, setMessage] = useState<SourceMessage>(null);
  const [tokens, setTokens] = useState<Readonly<Record<string, string>>>({});
  return (
    <Panel title="Custom sources" id="sources">
      {!data ? (
        resource.error ? <Notice tone="error">{resource.error.message}</Notice> : <Loading />
      ) : (
        <SourcesEditor
          key={JSON.stringify(data.sources)}
          overview={data}
          message={message}
          setMessage={setMessage}
          tokens={tokens}
          onTokens={(fresh) => {
            setTokens((current) => ({ ...current, ...fresh }));
          }}
          onSaved={set}
        />
      )}
    </Panel>
  );
}

function SourcesEditor({
  overview,
  message,
  setMessage,
  tokens,
  onTokens,
  onSaved,
}: {
  readonly overview: SourcesOverview;
  readonly message: SourceMessage;
  readonly setMessage: (message: SourceMessage) => void;
  readonly tokens: Readonly<Record<string, string>>;
  readonly onTokens: (fresh: Readonly<Record<string, string>>) => void;
  readonly onSaved: (next: SourcesOverview) => void;
}) {
  const { api } = useApi();
  const [sources, setSources] = useState<readonly CustomSource[]>(overview.sources.sources);
  const [kind, setKind] = useState<SourceKind>("push");
  const [name, setName] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const dirty = JSON.stringify(sources) !== JSON.stringify(overview.sources.sources);
  const saved = new Set(overview.sources.sources.map((s) => s.id));

  const add = (event: SyntheticEvent) => {
    event.preventDefault();
    if (!name.trim()) return;
    setSources((list) => [...list, newSource(kind, name.trim().slice(0, 40), list.map((s) => s.id))]);
    setName("");
    setMessage(null);
  };

  const save = () => {
    setBusy(true);
    setErrors({});
    api
      .putSources(sources)
      .then((next) => {
        setMessage({ tone: "ok", text: "Saved and applied." });
        onTokens(next.new_tokens);
        onSaved(next);
      })
      .catch((e: unknown) => {
        if (e instanceof ApiError) setErrors({ ...e.fieldErrors });
        setMessage({ tone: "error", text: errorText(e) });
      })
      .finally(() => {
        setBusy(false);
      });
  };

  const regenerate = (id: string) => {
    if (!window.confirm("Make a new token? Senders using the old one stop working at once.")) return;
    api.newToken(id).then(
      (result) => {
        onTokens({ [id]: result.token });
      },
      (e: unknown) => {
        setMessage({ tone: "error", text: errorText(e) });
      },
    );
  };

  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm leading-relaxed text-ink-dim">
        Add a feed to choose it by name in News &amp; feed ticker. Dashboard tiles can use any saved source.
      </p>
      {sources.length === 0 ? (
        <p className="text-sm text-ink-faint">No custom sources yet.</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {sources.map((source, index) => (
            <SourceCard
              key={`${source.id}-${index}`}
              source={source}
              errors={Object.fromEntries(
                Object.entries(errors)
                  .filter(([key]) => key.startsWith(`${index}.`))
                  .map(([key, value]) => [key.split(".").slice(2).join(".") || key.split(".")[1] || "", value]),
              )}
              saved={saved.has(source.id)}
              state={overview.states.find((s) => s.id === source.id)}
              token={tokens[source.id]}
              onChange={(next) => {
                setSources((list) => replaceAt(list, index, next));
                setMessage(null);
              }}
              onRemove={() => {
                setSources((list) => removeAt(list, index));
                setMessage(null);
              }}
              onRegenerate={() => {
                regenerate(source.id);
              }}
            />
          ))}
        </ul>
      )}
      <form onSubmit={add} className="grid gap-2 rounded-xs border border-dashed border-hairline-strong p-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-end">
        <Field label="New source" htmlFor="source-kind">
          <Select id="source-kind" value={kind} onChange={(e) => { setKind(e.target.value as SourceKind); }}>
            {(Object.keys(KIND_NAMES) as SourceKind[]).map((k) => (
              <option key={k} value={k}>
                {KIND_NAMES[k]}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Name" htmlFor="source-name">
          <TextInput id="source-name" value={name} maxLength={40} placeholder={kind === "rss" ? "Morning news" : "Front door"} onChange={(e) => { setName(e.target.value); }} />
        </Field>
        <Button type="submit" disabled={!name.trim() || sources.length >= MAX_SOURCES}>
          Add
        </Button>
      </form>
      <OpmlImport sources={sources} onImport={(added) => {
        setSources((list) => [...list, ...added]);
        setMessage({ tone: "ok", text: `Added ${added.length} ${added.length === 1 ? "feed" : "feeds"} to your draft. Save sources to keep them.` });
      }} />
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" onClick={save} busy={busy} disabled={!dirty}>
          Save sources
        </Button>
        <Button variant="ghost" disabled={!dirty || busy} onClick={() => { setSources(overview.sources.sources); setErrors({}); setMessage(null); }}>
          Revert
        </Button>
        <span className="ml-auto font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-faint">{dirty ? "Unsaved changes" : "Saved"}</span>
      </div>
    </div>
  );
}

function SourceCard({
  source,
  errors,
  saved,
  state,
  token,
  onChange,
  onRemove,
  onRegenerate,
}: {
  readonly source: CustomSource;
  readonly errors: Record<string, string>;
  readonly saved: boolean;
  readonly state: SourcesOverview["states"][number] | undefined;
  readonly token: string | undefined;
  readonly onChange: (next: CustomSource) => void;
  readonly onRemove: () => void;
  readonly onRegenerate: () => void;
}) {
  const id = `src-${source.id}`;
  return (
    <li className="flex flex-col gap-3 rounded-xs border border-hairline bg-panel-950/40 p-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-ink">{source.name}</p>
          <p className="font-mono text-[10.5px] tracking-[0.12em] text-ink-faint">
            {source.kind} · id {source.id}
          </p>
        </div>
        <Button size="sm" variant="danger" onClick={onRemove}>
          Remove
        </Button>
      </div>
      <Field label="Name" htmlFor={`${id}-name`} error={errors.name}>
        <TextInput id={`${id}-name`} value={source.name} maxLength={40} onChange={(e) => { onChange({ ...source, name: e.target.value }); }} />
      </Field>
      {source.kind === "webhook" && <WebhookFields source={source} saved={saved} state={state} token={token} onChange={onChange} onRegenerate={onRegenerate} errors={errors} />}
      {source.kind === "push" && <PushFields source={source} saved={saved} state={state} token={token} onChange={onChange} onRegenerate={onRegenerate} errors={errors} />}
      {(source.kind === "http" || source.kind === "rss") && (
        <>
          <Field label="URL" htmlFor={`${id}-url`} error={errors.url}>
            <TextInput id={`${id}-url`} type="url" value={source.url} spellCheck={false} autoCapitalize="off" onChange={(e) => { onChange({ ...source, url: e.target.value.trim() }); }} />
          </Field>
          <SwitchRow
            label="This is on my local network"
            hint="Allows private addresses. Off, only public addresses are fetched."
            checked={source.allow_private}
            onChange={(allow_private) => {
              onChange({ ...source, allow_private });
            }}
          />
          {isPrivateHost(source.url) && !source.allow_private && <Notice tone="warn">This looks like a local address: turn on “This is on my local network”.</Notice>}
          <Field label="Fetch every (s)" htmlFor={`${id}-interval`} error={errors.interval_s} hint={source.kind === "rss" ? "At least 300." : "At least 30."}>
            <TextInput id={`${id}-interval`} type="number" value={source.interval_s} onChange={(e) => { onChange({ ...source, interval_s: Number(e.target.value) }); }} />
          </Field>
        </>
      )}
      {source.kind === "http" && <HeaderFields headers={source.headers} onChange={(headers) => { onChange({ ...source, headers }); }} />}
      {source.kind === "file" && (
        <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_8rem]">
          <Field label="File" htmlFor={`${id}-path`} error={errors.path} hint="Inside the data directory's sources folder.">
            <TextInput id={`${id}-path`} value={source.path} spellCheck={false} autoCapitalize="off" onChange={(e) => { onChange({ ...source, path: e.target.value.trim() }); }} />
          </Field>
          <Field label="Format" htmlFor={`${id}-format`}>
            <Select id={`${id}-format`} value={source.format} onChange={(e) => { onChange({ ...source, format: e.target.value === "text" ? "text" : "json" }); }}>
              <option value="json">JSON</option>
              <option value="text">Text</option>
            </Select>
          </Field>
        </div>
      )}
      {saved && source.kind !== "webhook" && source.kind !== "push" && <FetchPreview id={source.id} />}
    </li>
  );
}

function WebhookFields({
  source,
  saved,
  state,
  token,
  errors,
  onChange,
  onRegenerate,
}: {
  readonly source: Extract<CustomSource, { kind: "webhook" }>;
  readonly saved: boolean;
  readonly state: SourcesOverview["states"][number] | undefined;
  readonly token: string | undefined;
  readonly errors: Record<string, string>;
  readonly onChange: (next: CustomSource) => void;
  readonly onRegenerate: () => void;
}) {
  const now = useNow(5000);
  const origin = window.location.origin;
  const path = state?.webhook_path ?? `/api/hooks/${source.id}`;
  return (
    <>
      {!saved ? (
        <p className="text-xs text-ink-faint">Save to create the webhook and its token.</p>
      ) : token ? (
        <div className="flex flex-col gap-2">
          <Notice tone="warn">Copy the URL now: the token in it is not shown again.</Notice>
          <CopyField id={`hook-url-${source.id}`} label={`${source.name} webhook URL`} value={webhookUrl(origin, path, token)} />
          <p className="break-all font-mono text-[11px] text-ink-faint">{curlExample(origin, path, token)}</p>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-2 text-xs text-ink-faint">
          <code className="font-mono text-ink-dim">POST {path}</code>
          <span>· token set · last delivery {ago(state?.last_delivery ?? null, now)}</span>
          <Button size="sm" onClick={onRegenerate}>
            New token
          </Button>
        </div>
      )}
      <SwitchRow
        label="Keep last reading after restart"
        hint="Save small deliveries locally, up to 8 KB including metadata. Leave off for sensitive data."
        checked={source.remember_last}
        onChange={(remember_last) => { onChange({ ...source, remember_last }); }}
      />
      <SwitchRow
        label="Raise an event"
        hint="Every delivery raises webhook/hook.<id>; triggers on the Automation page decide what happens."
        checked={source.raise_event}
        onChange={(raise_event) => {
          onChange({ ...source, raise_event });
        }}
      />
      {source.raise_event && (
        <Field label="Event title" htmlFor={`hook-title-${source.id}`} error={errors.event_title} hint="An expression such as message | truncate(40); empty uses the name.">
          <TextInput id={`hook-title-${source.id}`} value={source.event_title} spellCheck={false} autoCapitalize="off" onChange={(e) => { onChange({ ...source, event_title: e.target.value }); }} />
        </Field>
      )}
      <Field label="Stale after (s)" htmlFor={`hook-stale-${source.id}`} error={errors.stale_after_s}>
        <TextInput id={`hook-stale-${source.id}`} type="number" value={source.stale_after_s} onChange={(e) => { onChange({ ...source, stale_after_s: Number(e.target.value) }); }} />
      </Field>
    </>
  );
}

function PushFields({
  source,
  saved,
  state,
  token,
  errors,
  onChange,
  onRegenerate,
}: {
  readonly source: Extract<CustomSource, { kind: "push" }>;
  readonly saved: boolean;
  readonly state: SourcesOverview["states"][number] | undefined;
  readonly token: string | undefined;
  readonly errors: Record<string, string>;
  readonly onChange: (next: CustomSource) => void;
  readonly onRegenerate: () => void;
}) {
  const now = useNow(5000);
  const origin = window.location.origin;
  const path = state?.webhook_path ?? `/api/push/${source.id}`;
  return (
    <>
      {!saved ? (
        <p className="text-xs text-ink-faint">Save to create the push key and its token.</p>
      ) : token ? (
        <div className="flex flex-col gap-2">
          <Notice tone="warn">Copy the token now: it is not shown again.</Notice>
          <CopyField id={`push-token-${source.id}`} label={`${source.name} token`} value={token} />
          <p className="break-all font-mono text-[11px] text-ink-faint">{pushExample(origin, path, token)}</p>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-2 text-xs text-ink-faint">
          <code className="font-mono text-ink-dim">POST {path}</code>
          <span>· token set · last push {ago(state?.last_delivery ?? null, now)}</span>
          <Button size="sm" onClick={onRegenerate}>
            New token
          </Button>
        </div>
      )}
      <p className="text-xs leading-relaxed text-ink-faint">
        Send <code>value</code>, <code>text</code>, <code>title</code>, <code>unit</code>, <code>level</code> (info, ok, warn, error), <code>progress</code>, <code>items</code> and{" "}
        <code>ttl</code>; show it with a “Pushed value” tile. See docs/custom-sources.md.
      </p>
      <SwitchRow
        label="May raise notifications"
        hint="POST /api/notify with this token raises push/notify; triggers on the Automation page decide what happens."
        checked={source.allow_notify}
        onChange={(allow_notify) => {
          onChange({ ...source, allow_notify });
        }}
      />
      <SwitchRow
        label="May change what the display shows"
        hint="POST /api/goto/<app> with this token shows that app now. Anyone with the token can then choose the screen."
        checked={source.allow_control}
        onChange={(allow_control) => {
          onChange({ ...source, allow_control });
        }}
      />
      <Field label="Stale after (s)" htmlFor={`push-stale-${source.id}`} error={errors.stale_after_s} hint="Greyed out when nothing new arrives for this long.">
        <TextInput id={`push-stale-${source.id}`} type="number" value={source.stale_after_s} onChange={(e) => { onChange({ ...source, stale_after_s: Number(e.target.value) }); }} />
      </Field>
    </>
  );
}

function HeaderFields({ headers, onChange }: { readonly headers: readonly Header[]; readonly onChange: (next: readonly Header[]) => void }) {
  return (
    <div className="flex flex-col gap-2">
      <p className="font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">Headers</p>
      {headers.map((header, i) => (
        <div key={i} className="grid grid-cols-2 gap-2 sm:grid-cols-[10rem_6rem_minmax(0,1fr)_auto]">
          <TextInput aria-label="Header name" placeholder="Authorization" value={header.name} onChange={(e) => { onChange(replaceAt(headers, i, { ...header, name: e.target.value })); }} />
          <TextInput aria-label="Prefix" placeholder="Bearer " value={header.prefix} onChange={(e) => { onChange(replaceAt(headers, i, { ...header, prefix: e.target.value })); }} />
          <div className="col-span-2 sm:col-span-1">
            <TextInput
              aria-label="Credential name"
              placeholder="credential name (Settings → API credentials)"
              value={header.secret ?? ""}
              onChange={(e) => {
                onChange(replaceAt(headers, i, { ...header, secret: e.target.value || null, value: "" }));
              }}
            />
          </div>
          <Button size="sm" variant="ghost" onClick={() => { onChange(removeAt(headers, i)); }}>
            Remove
          </Button>
        </div>
      ))}
      <Button
        size="sm"
        className="self-start"
        disabled={headers.length >= 8}
        onClick={() => {
          onChange([...headers, { name: "", value: "", secret: null, prefix: "" }]);
        }}
      >
        Add header
      </Button>
    </div>
  );
}

function FetchPreview({ id }: { readonly id: string }) {
  const { api } = useApi();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const run = () => {
    setBusy(true);
    api
      .preview({ kind: "custom", source: id }, "")
      .then(setPreview, (e: unknown) => {
        setPreview({ ok: false, text: null, value: null, raw: null, received_at: null, error: errorText(e), kind: "missing" });
      })
      .finally(() => {
        setBusy(false);
      });
  };
  let body: ReactNode = null;
  if (preview) {
    body = preview.ok ? (
      <pre className="max-h-48 overflow-auto rounded-xs border border-hairline bg-panel-950 p-2 font-mono text-[11px] text-ink-dim">{preview.raw}</pre>
    ) : (
      <Notice tone="error">{preview.error}</Notice>
    );
  }
  return (
    <div className="flex flex-col gap-2">
      <Button size="sm" className="self-start" onClick={run} busy={busy}>
        Fetch now
      </Button>
      {body}
    </div>
  );
}
