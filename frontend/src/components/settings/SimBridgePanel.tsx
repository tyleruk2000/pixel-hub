import { useState, type SyntheticEvent } from "react";
import type { Bridge, NewBridgeToken, SimBridgeOverview } from "../../api/simbridge";
import { useApi } from "../../hooks/useApi";
import { useResource } from "../../hooks/useResource";
import { bridgeSummary, simName } from "../../lib/simbridge";
import { Button, CopyField, Field, Loading, Notice, Panel, StatusTag, TextInput } from "../ui";

/** Settings → Sim bridge: tokens for the PixelHub Sim Bridge on a gaming PC, and its status. */
export function SimBridgePanel() {
  const { api } = useApi();
  const { resource, reload } = useResource<SimBridgeOverview>(() => api.simBridge(), "sim-bridge", 5000);
  const [name, setName] = useState("Gaming PC");
  const [created, setCreated] = useState<NewBridgeToken | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const overview = resource.data;

  const create = (event: SyntheticEvent) => {
    event.preventDefault();
    if (!name.trim()) {
      setError("Give the bridge a name.");
      return;
    }
    setBusy(true);
    setError(null);
    api.createBridgeToken(name.trim()).then(
      (result) => {
        setBusy(false);
        setCreated(result);
        reload();
      },
      (e: unknown) => {
        setBusy(false);
        setError(e instanceof Error ? e.message : String(e));
      },
    );
  };

  const revoke = (bridge: Bridge) => {
    if (!window.confirm(`Revoke the token for “${bridge.name}”? That bridge disconnects at once.`)) return;
    api.revokeBridgeToken(bridge.id).then(
      () => {
        if (created?.bridge.id === bridge.id) setCreated(null);
        reload();
      },
      (e: unknown) => {
        setError(e instanceof Error ? e.message : String(e));
      },
    );
  };

  const connected = overview?.bridges.some((b) => b.connected) ?? false;
  return (
    <Panel
      title="Sim bridge"
      id="sim-bridge"
      aside={overview && <StatusTag status={connected ? "ok" : "off"}>{connected ? "Connected" : "No bridge online"}</StatusTag>}
    >
      <p className="mb-3 text-sm leading-relaxed text-ink-dim">
        The PixelHub Sim Bridge runs on the PC that runs iRacing or Microsoft Flight Simulator and streams telemetry
        here for the iRacing app. Each bridge gets its own token: it can only send telemetry, and revoking it
        disconnects the bridge at once.
      </p>
      {resource.status === "loading" && !overview ? (
        <Loading />
      ) : resource.error && !overview ? (
        <Notice tone="error">{resource.error.message}</Notice>
      ) : overview && overview.bridges.length > 0 ? (
        <ul className="mb-4 divide-y divide-hairline border border-hairline">
          {overview.bridges.map((bridge) => (
            <BridgeRow key={bridge.id} bridge={bridge} onRevoke={() => { revoke(bridge); }} />
          ))}
        </ul>
      ) : (
        <p className="mb-4 text-sm text-ink-faint">No bridge tokens yet.</p>
      )}
      {created && (
        <div className="mb-4 flex flex-col gap-2">
          <Notice tone="ok">
            Token for “{created.bridge.name}” created. Copy it now: it is not shown again. Paste it when the bridge
            asks (<code className="font-mono">pixelhub-sim-bridge setup</code>).
          </Notice>
          <CopyField value={created.token} label="Bridge token" id="sim-bridge-token" />
        </div>
      )}
      <form onSubmit={create} noValidate className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-start">
        <Field label="New bridge" htmlFor="sim-bridge-name" error={error ?? undefined}>
          <TextInput
            id="sim-bridge-name"
            value={name}
            maxLength={40}
            invalid={Boolean(error)}
            onChange={(e) => { setName(e.target.value); }}
          />
        </Field>
        <Button
          type="submit"
          variant="primary"
          busy={busy}
          disabled={overview ? overview.bridges.length >= overview.max_tokens : false}
          className="sm:mt-[1.4rem]"
        >
          New bridge token
        </Button>
      </form>
      <details className="mt-4 text-sm text-ink-dim">
        <summary className="cursor-pointer text-ink">Installing the bridge on Windows</summary>
        <ol className="mt-2 list-decimal space-y-1 pl-5 leading-relaxed">
          <li>
            Install Python 3.11 or newer and <code className="font-mono">uv</code> (or pipx), then from a copy of
            PixelHub run <code className="font-mono">uv run --project bridge pixelhub-sim-bridge setup</code>.
          </li>
          <li>Enter this server&apos;s address and paste the token created above.</li>
          <li>
            For iRacing install the extra once: <code className="font-mono">uv sync --project bridge --extra iracing</code>.
            For Microsoft Flight Simulator install the MSFS SDK (the bridge uses its SimConnect.dll).
          </li>
          <li>
            Start it with <code className="font-mono">pixelhub-sim-bridge run</code>; to start it with Windows, put a
            shortcut to that command in the Startup folder.
          </li>
        </ol>
        <p className="mt-2">
          No simulator here? <code className="font-mono">pixelhub-sim-bridge replay --sim iracing</code> plays a
          synthetic race on any computer. Full guide: <code className="font-mono">docs/sim-bridge.md</code> in the PixelHub source.
        </p>
      </details>
    </Panel>
  );
}

function BridgeRow({ bridge, onRevoke }: { readonly bridge: Bridge; readonly onRevoke: () => void }) {
  const summary = bridgeSummary(bridge);
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
      <div className="min-w-0 basis-full sm:flex-1 sm:basis-0">
        <div className="truncate text-sm text-ink">{bridge.name}</div>
        <div className="break-words text-xs text-ink-faint">
          {summary.detail}
          {bridge.bridge_version ? ` · bridge ${bridge.bridge_version}` : ""}
          {bridge.transport ? ` · ${bridge.transport}` : ""}
        </div>
        {bridge.sims.length > 0 && (
          <div className="break-words text-xs text-ink-faint">
            {bridge.sims.map((s) => `${simName(s.sim)}: ${s.running ? "running" : "closed"}`).join(" · ")}
            {bridge.dropped + bridge.invalid > 0 ? ` · ${bridge.dropped} dropped, ${bridge.invalid} invalid` : ""}
          </div>
        )}
      </div>
      <div className="ml-auto flex items-center gap-3 sm:ml-0">
        <StatusTag status={summary.tone}>{summary.label}</StatusTag>
        <Button size="sm" variant="danger" onClick={onRevoke}>
          Revoke
        </Button>
      </div>
    </li>
  );
}
