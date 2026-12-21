import { useState, type SyntheticEvent } from "react";
import { ApiError } from "../../api/client";
import { CA_CERT_URL } from "../../api/endpoints";
import type { CertInfo, HttpsStatus, NetworkInfo, TlsSettings } from "../../api/types";
import { useApi } from "../../hooks/useApi";
import { useResource } from "../../hooks/useResource";
import { daysUntil, httpsAddress, httpsSummary } from "../../lib/https";
import { Button, Field, Loading, Notice, Panel, Select, StatusTag, TextInput, Toggle } from "../ui";
import { TrustGuides } from "./TrustGuides";

const linkButton =
  "inline-flex h-10 items-center gap-2 rounded-xs border px-4 font-mono text-[11px] uppercase tracking-[0.14em] transition-colors";

export function HttpsPanel() {
  const { api } = useApi();
  const https = useResource<HttpsStatus>(() => api.https(), "https");
  const network = useResource<NetworkInfo>(() => api.network(), "network");
  const status = https.resource.data;
  const summary = status ? httpsSummary(status) : null;
  return (
    <Panel title="Security · HTTPS" id="https" aside={summary && <StatusTag status={summary.tone}>{summary.label}</StatusTag>}>
      <p className="mb-4 text-sm leading-relaxed text-ink-dim">
        Plain HTTP always stays on. Turn on HTTPS if a browser feature needs it or you prefer encryption on your
        network: PixelHub can make its own certificate (trust it once per device) or serve yours. Displays keep using
        HTTP.
      </p>
      {!status ? (
        https.resource.error ? <Notice tone="error">{https.resource.error.message}</Notice> : <Loading />
      ) : (
        <HttpsBody key={JSON.stringify(status.settings)} status={status} restart={network.resource.data?.restart ?? null} onChange={https.set} />
      )}
    </Panel>
  );
}

function HttpsBody({ status, restart, onChange }: { readonly status: HttpsStatus; readonly restart: NetworkInfo["restart"]; readonly onChange: (s: HttpsStatus) => void }) {
  const { api } = useApi();
  const [draft, setDraft] = useState<TlsSettings>(status.settings);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const dirty = JSON.stringify(draft) !== JSON.stringify(status.settings);
  const portValid = Number.isInteger(draft.port) && draft.port >= 1 && draft.port <= 65535;

  const save = (event: SyntheticEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    api.putHttps(draft).then(
      (updated) => { setBusy(false); onChange(updated); },
      (e: unknown) => { setBusy(false); setError(e instanceof Error ? e.message : String(e)); },
    );
  };

  return (
    <div className="flex flex-col gap-5">
      {!status.installed && <Notice tone="error">{status.message ?? "The optional tls extra is not installed."}</Notice>}
      <form onSubmit={save} noValidate className="grid gap-3 sm:grid-cols-[auto_minmax(0,8rem)_minmax(0,1fr)] sm:items-end">
        <Field label="HTTPS" htmlFor="https-enabled">
          <Toggle id="https-enabled" checked={draft.enabled} label="Serve HTTPS" disabled={!status.installed} onChange={(enabled) => { setDraft({ ...draft, enabled }); }} />
        </Field>
        <Field label="Port" htmlFor="https-port" error={portValid ? undefined : "1–65535"}>
          <TextInput id="https-port" inputMode="numeric" value={String(draft.port)} invalid={!portValid} onChange={(e) => { setDraft({ ...draft, port: Number(e.target.value) }); }} />
        </Field>
        <Field label="Certificate" htmlFor="https-mode">
          <Select id="https-mode" value={draft.mode} onChange={(e) => { setDraft({ ...draft, mode: e.target.value === "imported" ? "imported" : "generated" }); }}>
            <option value="generated">Generated here</option>
            <option value="imported">My own certificate</option>
          </Select>
        </Field>
        <div className="flex flex-wrap items-center gap-3 sm:col-span-3">
          <Button type="submit" variant="primary" busy={busy} disabled={!dirty || !portValid}>
            Apply
          </Button>
          {status.state === "serving" && (
            <a href={httpsAddress(window.location.hostname, status.settings.port)} className="font-mono text-xs text-amber underline-offset-4 hover:underline">
              {httpsAddress(window.location.hostname, status.settings.port)}
            </a>
          )}
        </div>
      </form>
      {error && <Notice tone="error">{error}</Notice>}
      {status.message && status.state !== "not_installed" && (
        <Notice tone={status.state === "error" ? "error" : "warn"}>
          {status.message}
          {status.state === "not_running" && <RestartLine restart={restart} />}
        </Notice>
      )}
      {status.settings.mode === "generated" ? <Generated status={status} onChange={onChange} /> : <Imported status={status} onChange={onChange} />}
      <p className="text-xs leading-relaxed text-ink-faint">
        PixelHub sends no HSTS header: HTTP stays available by design (for displays and for devices that do not trust
        the certificate). Logging in over HTTPS gives a separate, secure-only session.
      </p>
    </div>
  );
}

function RestartLine({ restart }: { readonly restart: NetworkInfo["restart"] }) {
  const { api } = useApi();
  const [note, setNote] = useState<string | null>(null);
  if (restart === null) return <span className="mt-1 block text-ink-dim">Restart PixelHub yourself to apply it.</span>;
  return (
    <span className="mt-2 flex flex-wrap items-center gap-2">
      <Button size="sm" onClick={() => { api.restart().then(() => { setNote("Restarting… this page reconnects when PixelHub is back."); }, (e: unknown) => { setNote(e instanceof Error ? e.message : String(e)); }); }}>
        Restart now
      </Button>
      <span className="text-xs text-ink-dim">{note ?? (restart === "container" ? "The container’s restart policy (restart: unless-stopped) starts it again." : "systemd starts it again.")}</span>
    </span>
  );
}

function CertDetails({ cert, title }: { readonly cert: CertInfo; readonly title: string }) {
  const days = daysUntil(cert.not_after);
  return (
    <section aria-label={title} className="border border-hairline bg-panel-950 p-3">
      <h3 className="label-engraved mb-2 text-ink-dim">{title}</h3>
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-xs">
        {cert.dns_names.length + cert.ip_addresses.length > 0 ? (
          <>
            <dt className="text-ink-faint">Names</dt>
            <dd className="break-all font-mono text-ink-dim">{[...cert.dns_names, ...cert.ip_addresses].join(", ")}</dd>
          </>
        ) : (
          <>
            <dt className="text-ink-faint">Name</dt>
            <dd className="break-words text-ink-dim">{cert.subject.split(",").find((part) => part.startsWith("CN="))?.slice(3) ?? cert.subject}</dd>
          </>
        )}
        <dt className="text-ink-faint">Expires</dt>
        <dd className={`font-mono ${days < 30 ? "text-amber" : "text-ink-dim"}`}>{cert.not_after.slice(0, 10)} · {days} days</dd>
        <dt className="text-ink-faint">SHA-256</dt>
        <dd className="break-all font-mono text-[11px] leading-relaxed text-ink">{cert.fingerprint_sha256}</dd>
      </dl>
    </section>
  );
}

function Generated({ status, onChange }: { readonly status: HttpsStatus; readonly onChange: (s: HttpsStatus) => void }) {
  const { api } = useApi();
  const [busy, setBusy] = useState<"cert" | "ca" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const regenerate = (newCa: boolean) => {
    if (newCa && !window.confirm("Make a new certificate authority? Every device that trusts the current one must trust the new one again.")) return;
    setBusy(newCa ? "ca" : "cert");
    api.regenerateCertificate(newCa).then(
      (updated) => { setBusy(null); onChange(updated); },
      (e: unknown) => { setBusy(null); setError(e instanceof Error ? e.message : String(e)); },
    );
  };
  return (
    <div className="flex flex-col gap-4">
      {status.ca ? (
        <>
          <CertDetails cert={status.ca} title="Local certificate authority: trust this" />
          {status.certificate && <CertDetails cert={status.certificate} title="Server certificate (renewed automatically)" />}
          <div className="flex flex-wrap gap-2">
            <a href={CA_CERT_URL} download className={`${linkButton} border-amber-dim bg-panel-800 text-amber hover:border-amber hover:bg-panel-700`}>
              Download CA certificate
            </a>
            <Button busy={busy === "cert"} onClick={() => { regenerate(false); }}>New server certificate</Button>
            <Button variant="danger" busy={busy === "ca"} onClick={() => { regenerate(true); }}>New CA…</Button>
          </div>
        </>
      ) : (
        <p className="text-sm text-ink-faint">The certificate authority is created when HTTPS is first turned on.</p>
      )}
      {status.warnings.map((w) => <Notice key={w} tone="warn">{w}</Notice>)}
      {error && <Notice tone="error">{error}</Notice>}
      <TrustGuides fingerprint={status.ca?.fingerprint_sha256 ?? null} />
    </div>
  );
}

function Imported({ status, onChange }: { readonly status: HttpsStatus; readonly onChange: (s: HttpsStatus) => void }) {
  const { api } = useApi();
  const [certificate, setCertificate] = useState("");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ tone: "ok" | "error"; lines: readonly string[] } | null>(null);
  const load = (file: File | undefined, set: (text: string) => void) => {
    if (file && file.size < 65_536) file.text().then(set, () => undefined);
  };
  const upload = (event: SyntheticEvent) => {
    event.preventDefault();
    setBusy(true);
    api.importCertificate(certificate, key).then(
      (response) => {
        setBusy(false);
        setCertificate("");
        setKey("");
        setResult({ tone: "ok", lines: ["Certificate stored.", ...response.warnings] });
        onChange(response.status);
      },
      (e: unknown) => {
        setBusy(false);
        setResult({ tone: "error", lines: [e instanceof ApiError ? e.message : String(e)] });
      },
    );
  };
  const remove = () => {
    if (!window.confirm("Remove the imported certificate and key?")) return;
    api.deleteImportedCertificate().then(() => api.https()).then(onChange, (e: unknown) => { setResult({ tone: "error", lines: [String(e)] }); });
  };
  const area = "min-h-28 w-full rounded-xs border border-hairline bg-panel-950 px-3 py-2 font-mono text-[11px] text-ink focus:border-amber-dim focus:outline-none";
  return (
    <div className="flex flex-col gap-3">
      {status.imported && (
        <>
          <CertDetails cert={status.imported} title="Imported certificate" />
          <div><Button size="sm" variant="danger" onClick={remove}>Remove</Button></div>
        </>
      )}
      <form onSubmit={upload} noValidate className="flex flex-col gap-3">
        <Field label="Certificate chain (PEM)" htmlFor="tls-cert" hint="Your server certificate first, then any intermediates.">
          <textarea id="tls-cert" className={area} spellCheck={false} value={certificate} placeholder="-----BEGIN CERTIFICATE-----" onChange={(e) => { setCertificate(e.target.value); }} />
          <input type="file" accept=".pem,.crt,.cer" aria-label="Load certificate file" className="text-xs text-ink-faint" onChange={(e) => { load(e.target.files?.[0], setCertificate); }} />
        </Field>
        <Field label="Private key (PEM, unencrypted)" htmlFor="tls-key" hint="Stored owner-only on this device and never shown or exported again.">
          <textarea id="tls-key" className={area} spellCheck={false} autoComplete="off" value={key} placeholder="-----BEGIN PRIVATE KEY-----" onChange={(e) => { setKey(e.target.value); }} />
          <input type="file" accept=".pem,.key" aria-label="Load key file" className="text-xs text-ink-faint" onChange={(e) => { load(e.target.files?.[0], setKey); }} />
        </Field>
        <div><Button type="submit" variant="primary" busy={busy} disabled={!certificate || !key}>Upload</Button></div>
      </form>
      {result && (
        <Notice tone={result.tone}>
          {result.lines.map((line) => <span key={line} className="block">{line}</span>)}
        </Notice>
      )}
    </div>
  );
}
