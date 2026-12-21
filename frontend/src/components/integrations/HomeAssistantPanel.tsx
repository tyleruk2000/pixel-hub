/** Settings → Home Assistant: URL, long-lived access token, test and status. */

import { useState, type SyntheticEvent } from "react";
import { ApiError } from "../../api/client";
import type { HomeAssistantOverview, HomeAssistantSettings, TestResult } from "../../api/integrations";
import { useApi } from "../../hooks/useApi";
import { useResource } from "../../hooks/useResource";
import { isPrivateHost, errorText } from "../../lib/integrations";
import { Button, Field, Loading, Notice, Panel, Readout, TextInput } from "../ui";
import { LinkTag, SwitchRow, TestOutcome } from "./common";

export function HomeAssistantPanel() {
  const { api } = useApi();
  const { resource, set } = useResource<HomeAssistantOverview>(() => api.homeAssistant(), "homeassistant", 10000);
  const data = resource.data;
  return (
    <Panel title="Home Assistant" id="homeassistant" aside={data ? <LinkTag state={data.status.state} /> : undefined}>
      {!data ? (
        resource.error ? <Notice tone="error">{resource.error.message}</Notice> : <Loading />
      ) : (
        <HomeAssistantForm key={JSON.stringify(data.settings)} overview={data} onSaved={set} />
      )}
    </Panel>
  );
}

function HomeAssistantForm({
  overview,
  onSaved,
}: {
  readonly overview: HomeAssistantOverview;
  readonly onSaved: (next: HomeAssistantOverview) => void;
}) {
  const { api } = useApi();
  const [draft, setDraft] = useState<HomeAssistantSettings>(overview.settings);
  const [token, setToken] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [test, setTest] = useState<TestResult | null>(null);
  const [busy, setBusy] = useState<"save" | "test" | null>(null);
  const status = overview.status;
  const dirty = JSON.stringify(draft) !== JSON.stringify(overview.settings) || token !== "";
  const looksLocal = isPrivateHost(draft.url);

  const change = (patch: Partial<HomeAssistantSettings>) => {
    setDraft((d) => ({ ...d, ...patch }));
    setMessage(null);
  };

  const save = (event: SyntheticEvent) => {
    event.preventDefault();
    setBusy("save");
    setErrors({});
    const stored = token ? api.putSecret("homeassistant.token", token) : Promise.resolve(undefined);
    stored
      .then(() => api.putHomeAssistant(draft))
      .then((next) => {
        setToken("");
        setMessage({ tone: "ok", text: "Saved and applied." });
        onSaved(next);
      })
      .catch((e: unknown) => {
        if (e instanceof ApiError) setErrors({ ...e.fieldErrors });
        setMessage({ tone: "error", text: errorText(e) });
      })
      .finally(() => {
        setBusy(null);
      });
  };

  const runTest = () => {
    setBusy("test");
    setTest(null);
    api
      .testHomeAssistant(draft, token || null)
      .then(setTest)
      .catch((e: unknown) => {
        setTest({ ok: false, message: errorText(e), elapsed_ms: null });
      })
      .finally(() => {
        setBusy(null);
      });
  };

  return (
    <form onSubmit={save} noValidate className="flex flex-col gap-4">
      <SwitchRow
        label="Connect to Home Assistant"
        hint="Tiles can show any entity's state or attribute; PixelHub follows only the entities tiles use, over the WebSocket API."
        checked={draft.enabled}
        onChange={(enabled) => {
          change({ enabled });
        }}
      />
      <Field label="URL" htmlFor="ha-url" error={errors.url ?? errors[""]} hint="The address you open Home Assistant at, e.g. http://homeassistant.local:8123">
        <TextInput id="ha-url" type="url" value={draft.url} placeholder="http://homeassistant.local:8123" spellCheck={false} autoCapitalize="off" onChange={(e) => { change({ url: e.target.value.trim() }); }} />
      </Field>
      <SwitchRow
        label="It is on my local network"
        hint="Allows private addresses (192.168.x.x, .local). Off, PixelHub only connects to public addresses."
        checked={draft.allow_private}
        onChange={(allow_private) => {
          change({ allow_private });
        }}
      />
      {looksLocal && !draft.allow_private && <Notice tone="warn">This looks like a local address: turn on “It is on my local network”.</Notice>}
      <Field
        label="Long-lived access token"
        htmlFor="ha-token"
        hint={
          <>
            {overview.token_set ? "Stored. Type to replace. " : ""}Create one in Home Assistant under your profile → Security → Long-lived access tokens.
            It stays on this server and is never sent to displays.
          </>
        }
      >
        <TextInput id="ha-token" type="password" autoComplete="off" value={token} placeholder={overview.token_set ? "••••••••" : ""} onChange={(e) => { setToken(e.target.value.trim()); }} />
      </Field>
      {draft.url.startsWith("https://") && (
        <SwitchRow label="Check the certificate" hint="Turn off only for a self-signed certificate you trust." checked={draft.verify_tls} onChange={(verify_tls) => { change({ verify_tls }); }} />
      )}
      {overview.settings.enabled && (
        <dl className="grid grid-cols-3 gap-px overflow-hidden rounded-xs border border-hairline bg-hairline">
          <Readout label="Version" value={status.version ?? "—"} />
          <Readout label="Entities used" value={status.watched} />
          <Readout label="Mode" value={status.state === "polling" ? "REST" : status.state === "connected" ? "Live" : "—"} />
        </dl>
      )}
      {overview.settings.enabled && status.last_error && <Notice tone={status.state === "polling" ? "warn" : "error"}>{status.last_error}</Notice>}
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      <TestOutcome result={test} />
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" variant="primary" busy={busy === "save"} disabled={!dirty}>
          Save
        </Button>
        <Button onClick={runTest} busy={busy === "test"} disabled={!draft.url || (!token && !overview.token_set)}>
          Test connection
        </Button>
        <span className="ml-auto font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-faint">{dirty ? "Unsaved changes" : "Saved"}</span>
      </div>
    </form>
  );
}
