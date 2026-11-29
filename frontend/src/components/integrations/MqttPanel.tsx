/** Settings → MQTT: connection, test, status, bundled broker, publishing and commands. */

import { useState, type SyntheticEvent } from "react";
import { ApiError } from "../../api/client";
import type { MqttOverview, MqttSettings, TestResult } from "../../api/integrations";
import { useApi } from "../../hooks/useApi";
import { errorText } from "../../lib/integrations";
import { useResource } from "../../hooks/useResource";
import { Button, CopyField, Field, Loading, Notice, Panel, Readout, Select, TextInput } from "../ui";
import { LinkTag, SubHeading, SwitchRow, TestOutcome } from "./common";
import { TopicInspector } from "./TopicInspector";

export function MqttPanel() {
  const { api } = useApi();
  const { resource, set } = useResource<MqttOverview>(() => api.mqtt(), "mqtt", 5000);
  const data = resource.data;
  return (
    <Panel title="MQTT" id="mqtt" aside={data ? <LinkTag state={data.settings.enabled ? data.status.state : "disabled"} /> : undefined}>
      {!data ? (
        resource.error ? <Notice tone="error">{resource.error.message}</Notice> : <Loading />
      ) : (
        <MqttForm key={JSON.stringify(data.settings)} overview={data} onSaved={set} />
      )}
    </Panel>
  );
}

type Draft = MqttSettings;

function MqttForm({ overview, onSaved }: { readonly overview: MqttOverview; readonly onSaved: (next: MqttOverview) => void }) {
  const { api } = useApi();
  const [draft, setDraft] = useState<Draft>(overview.settings);
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [test, setTest] = useState<TestResult | null>(null);
  const [busy, setBusy] = useState<"save" | "test" | "password" | null>(null);
  const [shownPassword, setShownPassword] = useState<{ username: string; password: string } | null>(null);
  const status = overview.status;
  const broker = overview.broker;
  const dirty = JSON.stringify(draft) !== JSON.stringify(overview.settings) || password !== "";
  const external = !draft.use_bundled_broker;
  const lan = draft.broker.host !== "127.0.0.1" && draft.broker.host !== "localhost" && draft.broker.host !== "::1";

  const change = (patch: Partial<Draft>) => {
    setDraft((d) => ({ ...d, ...patch }));
    setMessage(null);
  };
  const changeBroker = (patch: Partial<Draft["broker"]>) => {
    setDraft((d) => ({ ...d, broker: { ...d.broker, ...patch } }));
    setMessage(null);
  };

  const save = (event: SyntheticEvent) => {
    event.preventDefault();
    setBusy("save");
    setErrors({});
    const stored = password ? api.putSecret("mqtt.password", password) : Promise.resolve(undefined);
    stored
      .then(() => api.putMqtt(draft))
      .then((next) => {
        setPassword("");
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
      .testMqtt({ ...draft, enabled: true }, password || null)
      .then(setTest)
      .catch((e: unknown) => {
        setTest({ ok: false, message: errorText(e), elapsed_ms: null });
      })
      .finally(() => {
        setBusy(null);
      });
  };

  const newBrokerPassword = () => {
    if (overview.broker_password_set && !window.confirm("Replace the broker password? Clients using the old one are disconnected.")) return;
    setBusy("password");
    api
      .brokerPassword(null)
      .then(setShownPassword)
      .catch((e: unknown) => {
        setMessage({ tone: "error", text: errorText(e) });
      })
      .finally(() => {
        setBusy(null);
      });
  };

  if (!overview.client_installed) {
    return (
      <Notice tone="warn">
        MQTT support is not installed. Install it with <code className="font-mono">pip install &apos;pixelhub[mqtt]&apos;</code> (the
        Docker image includes it) and restart PixelHub.
      </Notice>
    );
  }

  return (
    <form onSubmit={save} noValidate className="flex flex-col gap-4">
      <SwitchRow
        label="Connect to a broker"
        hint="Use topics as tile sources, publish PixelHub's state and accept commands."
        checked={draft.enabled}
        onChange={(enabled) => {
          change({ enabled });
        }}
      />
      {draft.enabled && (
        <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-xs border border-hairline bg-hairline">
          <Readout label="Broker" value={status.broker ?? "—"} />
          <Readout label="Messages" value={status.messages_per_s} unit="/s" />
          <Readout label="Topics" value={status.topics_cached} />
          <Readout label="Subscriptions" value={status.subscriptions} />
        </dl>
      )}
      {draft.enabled && status.state === "error" && status.last_error && <Notice tone="error">{status.last_error}</Notice>}

      {draft.enabled && (
        <>
          <Field label="Broker" htmlFor="mqtt-target">
            <Select
              id="mqtt-target"
              value={draft.use_bundled_broker ? "bundled" : "external"}
              onChange={(e) => {
                change({ use_bundled_broker: e.target.value === "bundled" });
              }}
            >
              <option value="external">My broker (Mosquitto, Home Assistant, Venus OS…)</option>
              <option value="bundled" disabled={!draft.broker.enabled}>
                The broker bundled with PixelHub{draft.broker.enabled ? "" : " (turn it on below)"}
              </option>
            </Select>
          </Field>
          {external && (
            <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_7rem]">
              <Field label="Host" htmlFor="mqtt-host" error={errors.host ?? errors[""]}>
                <TextInput id="mqtt-host" value={draft.host} placeholder="192.168.1.10 or broker.local" spellCheck={false} autoCapitalize="off" onChange={(e) => { change({ host: e.target.value.trim() }); }} />
              </Field>
              <Field label="Port" htmlFor="mqtt-port" error={errors.port}>
                <TextInput id="mqtt-port" type="number" inputMode="numeric" value={draft.port} onChange={(e) => { change({ port: Number(e.target.value) }); }} />
              </Field>
              <Field label="Username" htmlFor="mqtt-user">
                <TextInput id="mqtt-user" value={draft.username} autoComplete="off" spellCheck={false} autoCapitalize="off" onChange={(e) => { change({ username: e.target.value }); }} />
              </Field>
              <Field label="Password" htmlFor="mqtt-password" className="sm:col-span-1" hint={overview.password_set ? "Stored. Type to replace." : "Stored as a credential."}>
                <TextInput id="mqtt-password" type="password" autoComplete="new-password" value={password} placeholder={overview.password_set ? "••••••••" : ""} onChange={(e) => { setPassword(e.target.value); }} />
              </Field>
            </div>
          )}
          {external && (
            <details className="group rounded-xs border border-hairline px-3 py-2">
              <summary className="cursor-pointer font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">TLS, client id and keepalive</summary>
              <div className="mt-3 flex flex-col gap-3">
                <SwitchRow label="TLS" hint="Encrypt the connection (usually port 8883)." checked={draft.tls} onChange={(tls) => { change({ tls, port: tls && draft.port === 1883 ? 8883 : !tls && draft.port === 8883 ? 1883 : draft.port }); }} />
                {draft.tls && (
                  <>
                    <Field label="CA certificate (PEM)" htmlFor="mqtt-ca" hint="Empty trusts the system's certificate authorities.">
                      <textarea id="mqtt-ca" rows={3} value={draft.ca_certificate} spellCheck={false} onChange={(e) => { change({ ca_certificate: e.target.value }); }} className="min-h-20 w-full rounded-xs border border-hairline bg-panel-950 px-3 py-2 font-mono text-xs text-ink focus:border-amber-dim focus:outline-none" />
                    </Field>
                    <SwitchRow label="Skip certificate check" hint="Only for a self-signed broker you control; the connection can then be intercepted." checked={draft.tls_insecure} onChange={(tls_insecure) => { change({ tls_insecure }); }} />
                  </>
                )}
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label="Client id" htmlFor="mqtt-client-id" hint="Empty: pixelhub-<instance>-<id>." error={errors.client_id}>
                    <TextInput id="mqtt-client-id" value={draft.client_id} spellCheck={false} autoCapitalize="off" onChange={(e) => { change({ client_id: e.target.value }); }} />
                  </Field>
                  <Field label="Keepalive (s)" htmlFor="mqtt-keepalive" error={errors.keepalive_s}>
                    <TextInput id="mqtt-keepalive" type="number" value={draft.keepalive_s} onChange={(e) => { change({ keepalive_s: Number(e.target.value) }); }} />
                  </Field>
                </div>
              </div>
            </details>
          )}
          <Field label="Values are stale after (s)" htmlFor="mqtt-stale" hint="Tiles grey out a topic that has been quiet this long." error={errors.stale_after_s}>
            <TextInput id="mqtt-stale" type="number" value={draft.stale_after_s} onChange={(e) => { change({ stale_after_s: Number(e.target.value) }); }} />
          </Field>
          <Field label="Victron portal id" htmlFor="mqtt-victron" hint="For Venus OS: PixelHub sends R/<portal id>/keepalive every 30 s so the GX device keeps publishing." error={errors.victron_portal_id}>
            <TextInput id="mqtt-victron" value={draft.victron_portal_id} placeholder="e.g. c0619ab12345" spellCheck={false} autoCapitalize="off" onChange={(e) => { change({ victron_portal_id: e.target.value.trim() }); }} />
          </Field>
        </>
      )}

      <SubHeading>Bundled broker</SubHeading>
      {!overview.broker_installed ? (
        <Notice tone="info">Not installed. Add it with <code className="font-mono">pip install &apos;pixelhub[broker]&apos;</code>, or run Mosquitto (see docs/mqtt.md).</Notice>
      ) : (
        <>
          <SwitchRow
            label="Run an MQTT broker in PixelHub"
            hint="For homes without one. In memory only: retained messages are lost on restart and nothing is written to the SD card."
            checked={draft.broker.enabled}
            onChange={(enabled) => {
              changeBroker({ enabled });
              if (!enabled && draft.use_bundled_broker) change({ use_bundled_broker: false });
            }}
          />
          {draft.broker.enabled && (
            <>
              {broker.running ? (
                <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-xs border border-hairline bg-hairline sm:grid-cols-3">
                  <Readout label="Listening" value={broker.address ?? "—"} tone="green" />
                  <Readout label="Clients" value={broker.clients} />
                  <Readout label="Messages" value={broker.messages_per_s} unit="/s" />
                </dl>
              ) : (
                broker.last_error && <Notice tone="error">{broker.last_error}</Notice>
              )}
              <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_7rem]">
                <Field label="Listen on" htmlFor="broker-host" error={errors["broker.host"] ?? errors.broker}>
                  <Select
                    id="broker-host"
                    value={draft.broker.host === "127.0.0.1" ? "127.0.0.1" : "0.0.0.0"}
                    onChange={(e) => {
                      const host = e.target.value;
                      changeBroker(host === "127.0.0.1" ? { host } : { host, allow_anonymous: false });
                    }}
                  >
                    <option value="127.0.0.1">This computer only (127.0.0.1)</option>
                    <option value="0.0.0.0">My local network (all interfaces)</option>
                  </Select>
                </Field>
                <Field label="Port" htmlFor="broker-port" error={errors["broker.port"]}>
                  <TextInput id="broker-port" type="number" value={draft.broker.port} onChange={(e) => { changeBroker({ port: Number(e.target.value) }); }} />
                </Field>
              </div>
              {lan && <Notice tone="warn">Devices on your network can connect with the username and password. Keep anonymous access off.</Notice>}
              <Field label="Username" htmlFor="broker-user" error={errors["broker.username"]}>
                <TextInput id="broker-user" value={draft.broker.username} spellCheck={false} autoCapitalize="off" onChange={(e) => { changeBroker({ username: e.target.value }); }} />
              </Field>
              <div className="flex flex-wrap items-center gap-2">
                <Button size="sm" onClick={newBrokerPassword} busy={busy === "password"}>
                  {overview.broker_password_set ? "New password" : "Create password"}
                </Button>
                <span className="text-xs text-ink-faint">{overview.broker_password_set ? "A password is stored." : "Created when you save."}</span>
              </div>
              {shownPassword && (
                <div className="flex flex-col gap-2">
                  <Notice tone="warn">Copy this password now: it is not shown again.</Notice>
                  <CopyField id="broker-password" label="Broker password" value={shownPassword.password} />
                </div>
              )}
              <SwitchRow
                label="Allow anonymous clients"
                hint="Only while listening on this computer."
                checked={draft.broker.allow_anonymous}
                disabled={lan}
                onChange={(allow_anonymous) => {
                  changeBroker({ allow_anonymous });
                }}
              />
            </>
          )}
        </>
      )}

      {draft.enabled && (
        <>
          <SubHeading>Publish PixelHub</SubHeading>
          <SwitchRow
            label="Publish state"
            hint={<>Online status (with a last will), current app and brightness under <code className="font-mono">{draft.base_topic}/{draft.instance}/…</code></>}
            checked={draft.publish_state}
            onChange={(publish_state) => {
              change(publish_state ? { publish_state } : { publish_state, publish_events: false, accept_commands: false, ha_discovery: false });
            }}
          />
          {draft.publish_state && (
            <>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Base topic" htmlFor="mqtt-base" error={errors.base_topic}>
                  <TextInput id="mqtt-base" value={draft.base_topic} spellCheck={false} autoCapitalize="off" onChange={(e) => { change({ base_topic: e.target.value }); }} />
                </Field>
                <Field label="Instance" htmlFor="mqtt-instance" error={errors.instance}>
                  <TextInput id="mqtt-instance" value={draft.instance} spellCheck={false} autoCapitalize="off" onChange={(e) => { change({ instance: e.target.value }); }} />
                </Field>
              </div>
              <SwitchRow label="Publish events" hint="Every event raised (by apps, webhooks or the API) as JSON on …/event." checked={draft.publish_events} onChange={(publish_events) => { change({ publish_events }); }} />
              <SwitchRow
                label="Accept commands"
                hint="Show an app, set brightness, raise events and notifications from …/set/… topics."
                checked={draft.accept_commands}
                onChange={(accept_commands) => {
                  change({ accept_commands });
                }}
              />
              {draft.accept_commands && (
                <Notice tone="warn">Anyone who can publish to this broker can then change what the display shows. Use broker credentials and ACLs.</Notice>
              )}
              <SwitchRow
                label="Home Assistant discovery"
                hint="Home Assistant creates a PixelHub device: app, brightness and a notify entity (controls need commands on)."
                checked={draft.ha_discovery}
                onChange={(ha_discovery) => {
                  change({ ha_discovery });
                }}
              />
              {draft.ha_discovery && (
                <Field label="Discovery prefix" htmlFor="mqtt-prefix" error={errors.discovery_prefix}>
                  <TextInput id="mqtt-prefix" value={draft.discovery_prefix} spellCheck={false} autoCapitalize="off" onChange={(e) => { change({ discovery_prefix: e.target.value }); }} />
                </Field>
              )}
            </>
          )}
        </>
      )}

      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      <TestOutcome result={test} />
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" variant="primary" busy={busy === "save"} disabled={!dirty}>
          Save
        </Button>
        {draft.enabled && (
          <Button onClick={runTest} busy={busy === "test"} disabled={draft.use_bundled_broker ? !broker.running : !draft.host}>
            Test connection
          </Button>
        )}
        <span className="ml-auto font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-faint">{dirty ? "Unsaved changes" : "Saved"}</span>
      </div>

      {overview.settings.enabled && status.state === "connected" && (
        <>
          <SubHeading>Topic inspector</SubHeading>
          <TopicInspector />
        </>
      )}
    </form>
  );
}
