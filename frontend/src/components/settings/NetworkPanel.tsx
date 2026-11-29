import { useState, type SyntheticEvent } from "react";
import { ApiError } from "../../api/client";
import type { NetworkInfo, SystemInfo } from "../../api/types";
import { useApi } from "../../hooks/useApi";
import { useResource } from "../../hooks/useResource";
import { Button, Field, Loading, Notice, Panel, StatusTag, TextInput } from "../ui";

const SOURCE_TEXT = {
  setting: "set here",
  bind: "the address PixelHub listens on",
  detected: "detected",
  local: "this machine only",
  container: "unknown inside a container",
} as const;

export function NetworkPanel({ system }: { readonly system: SystemInfo | null }) {
  const { api } = useApi();
  const network = useResource<NetworkInfo>(() => api.network(), "network");
  const info = network.resource.data;
  // Held here: the form re-mounts with the saved values after a save.
  const [saved, setSaved] = useState(false);
  return (
    <Panel title="Network" id="network">
      {!info ? (
        network.resource.error ? <Notice tone="error">{network.resource.error.message}</Notice> : <Loading />
      ) : (
        <>
          <dl className="mb-4 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-sm">
            <dt className="text-ink-faint">Public address</dt>
            <dd className="min-w-0 break-all font-mono text-ink">
              {info.address.url ?? "this device’s address"}
              <span className="ml-2 font-sans text-xs text-ink-faint">({SOURCE_TEXT[info.address.source]})</span>
            </dd>
          </dl>
          {info.address.url === null && (
            <Notice tone="warn" className="mb-4">
              PixelHub runs in a container, so it cannot see this computer’s network address (its own one is not
              reachable from your network). Open it at <span className="font-mono">http://&lt;this computer’s IP or name&gt;:8080</span>{" "}
              and enter that address below; the display’s setup screen and help texts then show it.
            </Notice>
          )}
          <NetworkForm
            key={JSON.stringify(info.settings)}
            info={info}
            saved={saved}
            onSaved={(updated) => { setSaved(true); network.set(updated); }}
            onEdit={() => { setSaved(false); }}
          />
        </>
      )}
      {system && system.network.length > 0 && (
        <ul className="mt-4 flex flex-col gap-2 border-t border-hairline pt-3">
          {system.network.map((iface) => (
            <li key={iface.name} className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <StatusTag status={iface.up ? "ok" : "off"}>{iface.name}</StatusTag>
              <span className="min-w-0 break-all font-mono text-xs text-ink-dim">{iface.addresses.join("  ")}</span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function NetworkForm({
  info,
  saved,
  onSaved,
  onEdit,
}: {
  readonly info: NetworkInfo;
  readonly saved: boolean;
  readonly onSaved: (info: NetworkInfo) => void;
  readonly onEdit: () => void;
}) {
  const { api } = useApi();
  const [publicUrl, setPublicUrl] = useState(info.settings.public_url);
  const [flasherUrl, setFlasherUrl] = useState(info.settings.flasher_url);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const dirty = publicUrl !== info.settings.public_url || flasherUrl !== info.settings.flasher_url;

  const save = (event: SyntheticEvent) => {
    event.preventDefault();
    setBusy(true);
    setErrors({});
    api.putNetwork({ public_url: publicUrl.trim(), flasher_url: flasherUrl.trim() }).then(
      (updated) => {
        setBusy(false);
        onSaved(updated);
      },
      (e: unknown) => {
        setBusy(false);
        if (e instanceof ApiError) setErrors({ ...e.fieldErrors });
        if (!(e instanceof ApiError) || Object.keys(e.fieldErrors).length === 0) setMessage(e instanceof Error ? e.message : String(e));
      },
    );
  };

  return (
    <form onSubmit={save} noValidate className="flex flex-col gap-3">
      <Field label="Public address" htmlFor="net-public" error={errors.public_url} hint="How people and devices reach PixelHub, e.g. http://pixelhub.local:8080. Shown on the display’s setup screen and in help texts, and advertised by mDNS. Empty: detected.">
        <TextInput id="net-public" placeholder="http://pixelhub.local:8080" value={publicUrl} spellCheck={false} autoCapitalize="off" invalid={Boolean(errors.public_url)} onChange={(e) => { setPublicUrl(e.target.value); setMessage(null); onEdit(); }} />
      </Field>
      <Field label="Firmware flasher link" htmlFor="net-flasher" error={errors.flasher_url} hint="Optional: a hosted web flasher for display firmware, linked from Devices. Browsers allow flashing over USB only from https:// or localhost pages.">
        <TextInput id="net-flasher" placeholder="https://…" value={flasherUrl} spellCheck={false} autoCapitalize="off" invalid={Boolean(errors.flasher_url)} onChange={(e) => { setFlasherUrl(e.target.value); setMessage(null); onEdit(); }} />
      </Field>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="primary" busy={busy} disabled={!dirty}>
          Save
        </Button>
        {(message ?? (saved && !dirty ? "Saved and applied." : null)) && (
          <span role="status" className="text-xs text-ink-dim">{message ?? "Saved and applied."}</span>
        )}
      </div>
    </form>
  );
}
