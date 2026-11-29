import { useEffect, useRef, useState, type SyntheticEvent } from "react";
import { ApiError } from "../api/client";
import { BACKUP_URL } from "../api/endpoints";
import type { GeneralSettings, Health, Secret, SystemInfo } from "../api/types";
import { DataSourcesPanel } from "../components/DataSourcesPanel";
import { GeneralForm } from "../components/GeneralForm";
import { CustomSourcesPanel } from "../components/integrations/CustomSourcesPanel";
import { HomeAssistantPanel } from "../components/integrations/HomeAssistantPanel";
import { MqttPanel } from "../components/integrations/MqttPanel";
import { Button, Field, Loading, Notice, PageHeader, Panel, StatusTag, TextInput } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useResource } from "../hooks/useResource";
import { formatBytes, formatDuration } from "../lib/format";

const SECRET_NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;

export function SettingsPage() {
  const { api } = useApi();
  const general = useResource<GeneralSettings>(() => api.general(), "general");
  const system = useResource<SystemInfo>(() => api.system(), "system", 30000);
  const health = useResource<Health>(() => api.health(), "health", 30000);

  useEffect(() => {
    document.title = "Settings · PixelHub";
  }, []);

  return (
    <>
      <PageHeader kicker="System" title="Settings" />
      <div className="grid gap-4 lg:grid-cols-12 lg:gap-5">
        <div className="flex min-w-0 flex-col gap-4 lg:col-span-7 lg:gap-5">
          <Panel title="Location, time & units">
            {general.resource.data ? (
              <GeneralForm initial={general.resource.data} onSaved={general.set} />
            ) : general.resource.error ? (
              <Notice tone="error">{general.resource.error.message}</Notice>
            ) : (
              <Loading />
            )}
          </Panel>
          <DataSourcesPanel />
          <MqttPanel />
          <HomeAssistantPanel />
          <CustomSourcesPanel />
          <SecretsPanel />
          <BackupPanel onRestored={general.reload} />
        </div>
        <div className="flex min-w-0 flex-col gap-4 lg:col-span-5 lg:gap-5">
          <AboutPanel system={system.resource.data} health={health.resource.data} />
          <NetworkPanel system={system.resource.data} />
          <PasswordPanel />
        </div>
      </div>
    </>
  );
}

function SecretsPanel() {
  const { api } = useApi();
  const { resource, reload } = useResource<Secret[]>(() => api.secrets(), "secrets");
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const save = (event: SyntheticEvent) => {
    event.preventDefault();
    const local: Record<string, string> = {};
    if (!SECRET_NAME.test(name)) local.name = "Letters, digits, '.', '_' or '-', starting with a letter or digit.";
    if (!value) local.value = "Enter the value.";
    setErrors(local);
    if (Object.keys(local).length) return;
    setBusy(true);
    api.putSecret(name, value).then(
      () => {
        setBusy(false);
        setMessage({ tone: "ok", text: `${name} stored.` });
        setName("");
        setValue("");
        reload();
      },
      (e: unknown) => {
        setBusy(false);
        setMessage({ tone: "error", text: e instanceof Error ? e.message : String(e) });
      },
    );
  };

  const clear = (secret: string) => {
    if (!window.confirm(`Clear the credential “${secret}”? Apps using it stop working until it is set again.`)) return;
    api.deleteSecret(secret).then(reload, (e: unknown) => {
      setMessage({ tone: "error", text: e instanceof Error ? e.message : String(e) });
    });
  };

  return (
    <Panel title="API credentials">
      <p className="mb-3 text-sm leading-relaxed text-ink-dim">
        Keys for data services. Values are write-only: they are never shown again or included in backups. They are
        protected by the data directory&apos;s file permissions (owner only), not encrypted.
      </p>
      {resource.status === "loading" ? (
        <Loading />
      ) : resource.data && resource.data.length > 0 ? (
        <ul className="mb-4 divide-y divide-hairline border border-hairline">
          {resource.data.map((secret) => (
            <li key={secret.name} className="flex items-center gap-3 px-3 py-2">
              <span className="min-w-0 flex-1 truncate font-mono text-sm text-ink">{secret.name}</span>
              <StatusTag status="ok">Set</StatusTag>
              <Button
                size="sm"
                onClick={() => {
                  setName(secret.name);
                  setValue("");
                }}
              >
                Replace
              </Button>
              <Button size="sm" variant="danger" onClick={() => { clear(secret.name); }}>
                Clear
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mb-4 text-sm text-ink-faint">No credentials stored. The built-in apps need none.</p>
      )}
      <form onSubmit={save} noValidate className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-start">
        <Field label="Name" htmlFor="secret-name" error={errors.name}>
          <TextInput id="secret-name" placeholder="openweather.api_key" value={name} spellCheck={false} autoCapitalize="off" invalid={Boolean(errors.name)} onChange={(e) => { setName(e.target.value); }} />
        </Field>
        <Field label="Value" htmlFor="secret-value" error={errors.value}>
          <TextInput id="secret-value" type="password" autoComplete="off" value={value} invalid={Boolean(errors.value)} onChange={(e) => { setValue(e.target.value); }} />
        </Field>
        <Button type="submit" variant="primary" busy={busy} className="sm:mt-[1.4rem]">
          Store
        </Button>
      </form>
      {message && <Notice tone={message.tone} className="mt-3">{message.text}</Notice>}
    </Panel>
  );
}

function BackupPanel({ onRestored }: { readonly onRestored: () => void }) {
  const { api } = useApi();
  const file = useRef<HTMLInputElement>(null);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const restore = (selected: File | undefined) => {
    if (!selected) return;
    setMessage(null);
    if (selected.size > 1_000_000) {
      setMessage({ tone: "error", text: "That file is too large to be a PixelHub backup." });
      return;
    }
    selected
      .text()
      .then((text) => {
        let parsed: unknown;
        try {
          parsed = JSON.parse(text);
        } catch {
          throw new ApiError(400, "That file is not JSON.");
        }
        if (!window.confirm("Replace all current settings with this backup? Credentials and the password are kept.")) return null;
        setBusy(true);
        return api.restore(parsed);
      })
      .then((result) => {
        if (!result) return;
        const skipped = result.skipped_apps.length ? ` Skipped (not installed): ${result.skipped_apps.join(", ")}.` : "";
        setMessage({ tone: "ok", text: `Restored settings for ${result.restored_apps.length} app(s).${skipped}` });
        onRestored();
      })
      .catch((e: unknown) => {
        const detail = e instanceof ApiError && Object.keys(e.fieldErrors).length ? ` ${Object.entries(e.fieldErrors).slice(0, 3).map(([k, v]) => `${k}: ${v}`).join("; ")}` : "";
        setMessage({ tone: "error", text: `Not restored. ${e instanceof Error ? e.message : String(e)}${detail}` });
      })
      .finally(() => {
        setBusy(false);
        if (file.current) file.current.value = "";
      });
  };

  return (
    <Panel title="Backup & restore">
      <p className="mb-4 text-sm leading-relaxed text-ink-dim">
        A JSON file with display, location, rotation and every app&apos;s settings. Credentials and the password are
        never included.
      </p>
      <div className="flex flex-wrap gap-2">
        <a
          href={BACKUP_URL}
          download
          className="inline-flex h-10 items-center rounded-xs border border-amber-dim bg-panel-800 px-4 font-mono text-[11px] uppercase tracking-[0.14em] text-amber hover:border-amber hover:bg-panel-700"
        >
          Download backup
        </a>
        <input
          ref={file}
          id="restore-file"
          type="file"
          accept="application/json,.json"
          className="sr-only"
          onChange={(e) => {
            restore(e.target.files?.[0]);
          }}
        />
        <Button busy={busy} onClick={() => file.current?.click()}>
          Restore from file…
        </Button>
      </div>
      {message && <Notice tone={message.tone} className="mt-3">{message.text}</Notice>}
    </Panel>
  );
}

function AboutPanel({ system, health }: { readonly system: SystemInfo | null; readonly health: Health | null }) {
  const problems = health?.problems ?? [];
  const unhealthy = Object.entries(health?.apps ?? {}).filter(([, h]) => h.status !== "ok");
  const dataErrors = health?.provider_errors ?? [];
  return (
    <Panel title="Software & diagnostics" aside={health && <StatusTag status={health.status === "ok" ? "ok" : "degraded"}>{health.status === "ok" ? "Nominal" : "Degraded"}</StatusTag>}>
      {!system ? (
        <Loading />
      ) : (
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-sm">
          <dt className="text-ink-faint">PixelHub</dt>
          <dd className="font-mono text-ink">{system.version}</dd>
          <dt className="text-ink-faint">Host</dt>
          <dd className="truncate font-mono text-ink-dim">{system.hostname}</dd>
          <dt className="text-ink-faint">Platform</dt>
          <dd className="truncate text-ink-dim">{system.platform}</dd>
          <dt className="text-ink-faint">Python</dt>
          <dd className="font-mono text-ink-dim">{system.python}</dd>
          <dt className="text-ink-faint">Running for</dt>
          <dd className="font-mono text-ink-dim">{formatDuration(system.uptime_s)}</dd>
          <dt className="text-ink-faint">Host up</dt>
          <dd className="font-mono text-ink-dim">{formatDuration(system.host_uptime_s)}</dd>
          <dt className="text-ink-faint">Data</dt>
          <dd className="break-all font-mono text-xs text-ink-dim">
            {system.disk.path} · {formatBytes(system.disk.free)} free
          </dd>
        </dl>
      )}
      {(problems.length > 0 || unhealthy.length > 0 || dataErrors.length > 0) && (
        <ul className="mt-3 flex flex-col gap-2">
          {unhealthy.map(([id, h]) => (
            <li key={id}>
              <Notice tone={h.status === "failed" ? "error" : "warn"}>
                <span className="font-mono">{id}</span>: {h.message}
              </Notice>
            </li>
          ))}
          {dataErrors.map((line) => (
            <li key={line}>
              <Notice tone="warn">Data source {line}</Notice>
            </li>
          ))}
          {problems.map((p) => (
            <li key={p.source + p.message}>
              <Notice tone="warn">
                <span className="font-mono">{p.source}</span>: {p.message}
              </Notice>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function NetworkPanel({ system }: { readonly system: SystemInfo | null }) {
  return (
    <Panel title="Network">
      {!system ? (
        <Loading />
      ) : system.network.length === 0 ? (
        <p className="text-sm text-ink-faint">No network interfaces besides loopback.</p>
      ) : (
        <ul className="flex flex-col gap-2">
          {system.network.map((iface) => (
            <li key={iface.name} className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <StatusTag status={iface.up ? "ok" : "off"}>{iface.name}</StatusTag>
              <span className="min-w-0 break-all font-mono text-xs text-ink-dim">{iface.addresses.join("  ")}</span>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 text-xs text-ink-faint">
        Displays and phones reach PixelHub at <span className="font-mono text-ink-dim">{window.location.host}</span>.
      </p>
    </Panel>
  );
}

function PasswordPanel() {
  const { api, signedOut } = useApi();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    const local: Record<string, string> = {};
    if (!current) local.current = "Enter the current password.";
    if (next.length < 8) local.next = "At least 8 characters.";
    else if (next !== confirm) local.confirm = "The passwords do not match.";
    setErrors(local);
    setMessage(null);
    if (Object.keys(local).length) return;
    setBusy(true);
    api.changePassword(current, next).then(
      () => {
        setBusy(false);
        setCurrent("");
        setNext("");
        setConfirm("");
        setMessage({ tone: "ok", text: "Password changed. Other sessions were logged out." });
      },
      (e: unknown) => {
        setBusy(false);
        if (e instanceof ApiError && e.status === 403) setErrors({ current: "That is not the current password." });
        else setMessage({ tone: "error", text: e instanceof Error ? e.message : String(e) });
      },
    );
  };

  return (
    <Panel title="Admin password">
      <form onSubmit={submit} noValidate className="flex flex-col gap-3">
        <Field label="Current password" htmlFor="pw-current" error={errors.current}>
          <TextInput id="pw-current" type="password" autoComplete="current-password" value={current} invalid={Boolean(errors.current)} onChange={(e) => { setCurrent(e.target.value); }} />
        </Field>
        <Field label="New password" htmlFor="pw-new" error={errors.next}>
          <TextInput id="pw-new" type="password" autoComplete="new-password" value={next} invalid={Boolean(errors.next)} onChange={(e) => { setNext(e.target.value); }} />
        </Field>
        <Field label="Repeat new password" htmlFor="pw-confirm" error={errors.confirm}>
          <TextInput id="pw-confirm" type="password" autoComplete="new-password" value={confirm} invalid={Boolean(errors.confirm)} onChange={(e) => { setConfirm(e.target.value); }} />
        </Field>
        {message && <Notice tone={message.tone}>{message.text}</Notice>}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" busy={busy}>
            Change password
          </Button>
          <Button
            variant="ghost"
            onClick={() => {
              api.logout().then(signedOut, signedOut);
            }}
          >
            Log out
          </Button>
        </div>
      </form>
    </Panel>
  );
}
