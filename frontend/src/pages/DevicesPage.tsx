import { lazy, Suspense, useEffect, useState, type ReactNode, type SyntheticEvent } from "react";
import type { AppInfo, Automation, Discovery, DisplayProfile, PendingDevice, DisplayTarget } from "../api/types";
import { PanelButton } from "../components/panel";
import { DeviceLamp, SignalBars } from "../components/devices";
import { Button, Field, Loading, Notice, PageHeader, Panel, Select, TextInput, Toggle } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { navigate, useLinkHandler } from "../hooks/useLocation";
import { BrowserScreens } from "../dashboard/BrowserScreens";
import { useScreens } from "../hooks/useScreens";
import { confirmDiscard } from "../hooks/useUnsavedChanges";
import { useNow } from "../hooks/useNow";
import { useResource } from "../hooks/useResource";
import { FlasherPanel } from "../components/FlasherPanel";
import { assignmentLabel, emulatorPath, codeComplete, formatCode, groupTargets, resolutionLabel, technologyLabel } from "../lib/devices";
import { sampleProfile } from "../lib/samples";
import { formatAge } from "../lib/format";

const PanoramaBuilder = lazy(() => import("../components/PanoramaBuilder"));
const Fleet = lazy(() => import("../components/Fleet"));
const tools = ["Floor plan", "Display groups", "Screen Doctor"] as const;

type DisplayFilter = DisplayTarget["kind"] | "all" | "browser";
const displayTypes = [
  { value: "all", label: "All displays" },
  { value: "main", label: "Main output" },
  { value: "device", label: "Physical displays" },
  { value: "virtual", label: "Virtual displays" },
  { value: "browser", label: "Browser screens" },
] as const;

export function DevicesPage() {
  const { api } = useApi();
  const { targets, browsers } = useScreens();
  const pending = useResource<PendingDevice[]>(() => api.pendingDevices(), "pending", 3000);
  const apps = useResource<AppInfo[]>(() => api.apps(), "apps");
  const automation = useResource<Automation>(() => api.automation(), "automation");
  const [panorama, setPanorama] = useState(false);
  const [tool, setTool] = useState<(typeof tools)[number] | null>(null);
  const [kind, setKind] = useState<DisplayFilter>("all");
  const [query, setQuery] = useState("");
  const all = targets.resource.data ?? [];
  const screens = browsers.resource.data ?? [];
  const needle = query.trim().toLowerCase();
  const filters = displayTypes.map(({ value, label }) => ({
    value,
    label,
    count: value === "all" ? all.length + screens.length : value === "browser" ? screens.length : all.filter((target) => target.kind === value).length,
  }));
  const changeKind = (value: DisplayFilter) => {
    if (value === "all" || value === "browser" || confirmDiscard()) setKind(value);
  };
  const browserMatches = screens.filter((screen) => `${screen.name} ${screen.group} ${screen.dashboard_name}`.toLowerCase().includes(needle));
  const visible = all.filter((target) => (kind === "all" || target.kind === kind)
    && `${target.name} ${target.group} ${target.model}`.toLowerCase().includes(needle));

  useEffect(() => {
    document.title = "Devices · PixelHub";
  }, []);

  const appName = (id: string) => apps.resource.data?.find((a) => a.id === id)?.manifest.name ?? id;
  const playlistName = (id: string) => automation.resource.data?.settings.playlists.find((p) => p.id === id)?.name ?? id;

  return (
    <>
      <PageHeader kicker="Output" title="Devices">
        <div className="grid w-full grid-cols-2 gap-2 sm:flex sm:flex-wrap [&>*]:inline-flex [&>*]:min-h-10 [&>*]:items-center [&>*]:justify-center [&>*]:rounded-xs [&>*]:border [&>*]:px-2 [&>*]:text-center [&>*]:text-sm">
          <a href="#pair-display" className="border-amber-dim bg-amber/10 text-amber hover:border-amber hover:bg-amber/15">
            Pair physical display
          </a>
          <a
            id="add-virtual-trigger"
            href="#add-virtual"
            onClick={(event) => {
              if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
              event.preventDefault();
              if (window.location.hash !== "#add-virtual") window.history.pushState(null, "", "#add-virtual");
              focusVirtualSetup();
            }}
            className="border-hairline bg-panel-800 text-ink hover:border-hairline-strong"
          >
            Add virtual display
          </a>
          <a href="#add-browser" onClick={() => { setKind("all"); setQuery(""); }} className="border-hairline bg-panel-800 text-ink hover:border-hairline-strong">
            Add browser screen
          </a>
          <button type="button" className="border-hairline bg-panel-800 text-ink hover:border-hairline-strong disabled:opacity-50"
            aria-expanded={panorama} disabled={panorama} onClick={() => { setPanorama(true); }}>
            Build panorama
          </button>
        </div>
      </PageHeader>
      <div className="-mt-3 mb-3 flex flex-wrap items-center gap-x-5 text-sm sm:-mt-2">
        <span className="label-engraved hidden sm:inline">Shared defaults</span>
        <a href="/try" className="inline-flex min-h-10 items-center text-sm text-amber hover:underline">Try a display</a>
        <a href="/automation?screen=main" className="inline-flex min-h-10 items-center text-amber hover:underline">Main schedule</a>
        <a href="/displays" className="inline-flex min-h-10 items-center text-amber hover:underline">Main output settings</a>
      </div>
      <div className="mb-4 flex flex-wrap gap-2" role="group" aria-label="Display tools">
        {tools.map((name) => (
          <PanelButton key={name} pressed={name === tool} className="min-h-10" onClick={() => {
            if (!tool || confirmDiscard()) setTool(name === tool ? null : name);
          }}>{name}</PanelButton>
        ))}
      </div>
      {tool && (
        <Suspense fallback={<Loading label="Opening display tools" />}>
          <Fleet key={tool} tool={tool} apps={apps.resource.data ?? []}
            playlists={automation.resource.data?.settings.playlists ?? []}
            onClose={() => { if (confirmDiscard()) setTool(null); }} />
        </Suspense>
      )}
      {panorama && (
        <Suspense fallback={<Loading label="Opening panorama builder" />}>
          <PanoramaBuilder appName={appName} playlistName={playlistName} onClose={() => { setPanorama(false); }} />
        </Suspense>
      )}
      <div className="mb-5 flex flex-wrap items-center gap-2 sm:gap-3">
        <div className="w-full sm:max-w-sm">
          <TextInput type="search" aria-label="Find a display" value={query} placeholder="Find by name, room or model" onChange={(event) => { setQuery(event.target.value); }} />
        </div>
        <div className="min-w-0 flex-1 sm:hidden">
          <Select aria-label="Display types" value={kind} onChange={(event) => { changeKind(event.target.value as DisplayFilter); }}>
            {filters.map(({ value, label, count }) => <option key={value} value={value}>{label} ({count})</option>)}
          </Select>
        </div>
        {(query || kind !== "all") && (
          <button type="button" className="min-h-10 text-sm text-amber hover:underline" onClick={() => { setKind("all"); setQuery(""); }}>
            Clear filters
          </button>
        )}
        <div role="group" aria-label="Display types" className="hidden w-full flex-wrap gap-1 sm:flex">
          {filters.map(({ value, label, count }) => (
            <PanelButton key={value} pressed={kind === value} onClick={() => { changeKind(value); }}>
              {label} · {count}
            </PanelButton>
          ))}
        </div>
      </div>
      <div className="grid gap-4 lg:grid-cols-12 lg:gap-5">
        <div className="flex min-w-0 flex-col gap-4 lg:col-span-8 lg:gap-5">
          {kind !== "browser" && (targets.resource.data ? (
            visible.length > 0 ? <TargetList targets={visible} appName={appName} playlistName={playlistName} /> : kind === "all" && browserMatches.length > 0 ? null : (
              <Notice>No displays match. Try another search or filter, or create a virtual display to preview a screen in your browser.</Notice>
            )
          ) : targets.resource.error ? (
            <Notice tone="error">{targets.resource.error.message}</Notice>
          ) : (
            <Loading />
          ))}
          {(kind === "all" || kind === "browser") && <>
            {browsers.resource.error && <Notice tone="error">{browsers.resource.error.message}</Notice>}
            <BrowserScreens screens={browserMatches} onChanged={browsers.reload} onSelect={(id) => { navigate(`/?screen=${id}`); }} />
          </>}
        </div>
        <div className={`flex min-w-0 flex-col gap-4 lg:col-span-4 lg:gap-5 ${(pending.resource.data?.length ?? 0) > 0 ? "order-first lg:order-none" : ""}`}>
          <PairPanel
            pending={pending.resource.data ?? []}
            targets={targets.resource.data ?? []}
            onPaired={(target) => {
              pending.reload();
              targets.reload();
              navigate(`/devices/${target.id}`);
            }}
            onRejected={pending.reload}
          />
          <AddVirtualPanel
            onAdded={(target) => {
              targets.reload();
              navigate(`/devices/${target.id}`);
            }}
          />
          <DiscoveryPanel />
          <FlasherPanel />
          <p className="px-1 text-xs leading-relaxed text-ink-faint">
            Network displays pair and stream over plain HTTP on your LAN, even when PixelHub also serves HTTPS:
            anyone on the same network can read what they show and could impersonate a paired display. Keep sensitive
            content off shared networks. See docs/devices.md.
          </p>
        </div>
      </div>
    </>
  );
}

function TargetList({
  targets,
  appName,
  playlistName,
}: {
  readonly targets: readonly DisplayTarget[];
  readonly appName: (id: string) => string;
  readonly playlistName: (id: string) => string;
}) {
  const now = useNow(5000);
  return (
    <>
      {groupTargets(targets).map(({ group, targets: members }) => (
        <section key={group || "-"} aria-label={group || "Displays"} className="flex flex-col gap-2.5">
          <h2 className="label-engraved flex items-center gap-3 text-ink-dim">
            {group || "Displays"}
            <span className="text-ink-faint">{members.length}</span>
            <span aria-hidden="true" className="h-px flex-1 bg-hairline" />
          </h2>
          <ul className="flex flex-col gap-2.5">
            {members.map((target) => (
              <TargetRow key={target.id} target={target} now={now} appName={appName} playlistName={playlistName} />
            ))}
          </ul>
        </section>
      ))}
    </>
  );
}

function ago(iso: string | null, now: number): string {
  return iso ? `${formatAge(now - new Date(iso).getTime())} ago` : "—";
}

/** Show the panel's installed shape without starting a live preview. */
function DisplayShape({ target, selected }: { readonly target: DisplayTarget; readonly selected: boolean }) {
  const { native_width: w, native_height: h } = target.capabilities;
  const sideways = target.settings.orientation % 180 !== 0;
  const scale = Math.min(46 / (sideways ? h : w), 34 / (sideways ? w : h));
  const width = (sideways ? h : w) * scale;
  const height = (sideways ? w : h) * scale;
  const paper = target.technology === "eink";
  return (
    <svg aria-hidden="true" viewBox="0 0 56 48" className={`mt-1 w-12 shrink-0 sm:w-16 ${selected ? "text-amber" : "text-ink-dim"}`}>
      <g transform={`translate(${28 - width / 2} ${24 - height / 2})`}>
        <rect x="-3" y="-3" width={width + 6} height={height + 6} rx="2" stroke="currentColor" fill="#151a1b" />
        <rect width={width} height={height} fill={paper ? "#d9ddd5" : "#050607"} />
        {Array.from({ length: 3 }, (_, i) => (
          <path key={i} d={`M${width * 0.12} ${height * (0.25 + i * 0.25)}h${width * (i === 1 ? 0.75 : 0.48)}`}
            stroke={paper ? "#151a1b" : "currentColor"} strokeWidth="1.6" strokeDasharray={target.technology === "led_matrix" ? "1.6 1.3" : undefined} />
        ))}
      </g>
    </svg>
  );
}

function TargetRow({
  target,
  now,
  appName,
  playlistName,
}: {
  readonly target: DisplayTarget;
  readonly now: number;
  readonly appName: (id: string) => string;
  readonly playlistName: (id: string) => string;
}) {
  const onLink = useLinkHandler();
  const selected = useScreens().id === target.id;
  const t = target.telemetry;
  const device = target.kind === "device";
  const refresh = target.effective.mode === "pull" ? `${target.settings.refresh_interval_s} s poll` : target.effective.mode === "push" ? `${target.effective.max_frame_rate} fps` : "live";
  const brightness = target.effective.brightness;
  return (
    <li className={`surface rounded-sm ${selected ? "ring-1 ring-amber-dim" : ""}`}>
      <div className="group flex min-w-0 flex-col gap-3 p-4">
        <div className="flex min-w-0 items-start justify-between gap-3">
          <DisplayShape target={target} selected={selected} />
          <div className="min-w-0 flex-1">
            <h3 className="break-words font-medium text-ink"><a href={`/devices/${target.id}`} onClick={onLink} className="hover:text-amber">{target.name}</a></h3>
            <p className="mt-1 font-mono text-[10px] uppercase tracking-wider text-amber">{target.kind === "main" ? "Shared main output" : device ? "Physical display" : "Virtual display · browser"}</p>
            <p className="mt-0.5 truncate font-mono text-[11px] text-ink-faint">
              {technologyLabel(target.technology)} · {resolutionLabel(target)}{device && ` · ${target.model}`}
            </p>
          </div>
          <div className="flex flex-col items-end gap-2">
            {selected && <span className="label-engraved text-amber">Selected</span>}
            {device && <DeviceLamp status={target.status} />}
          </div>
        </div>
        <dl className="grid grid-cols-2 gap-px bg-hairline font-mono text-[11px] sm:grid-cols-4">
          <Cell label="Showing" value={target.app ? appName(target.app) : "—"} tone="amber" />
          <Cell label="Assignment" value={assignmentLabel(target.assignment, appName, playlistName)} />
          <Cell label="Refresh" value={refresh} />
          <Cell label="Brightness" value={brightness === null ? "n/a" : `${brightness}%`} />
          {device && (
            <>
              <Cell label="Last seen" value={ago(t.last_seen, now)} />
              <Cell label="Address" value={t.address ?? "—"} />
              <Cell label="Wi-Fi" value={t.rssi_dbm === null ? "—" : <SignalBars rssi={t.rssi_dbm} />} />
              <Cell label="Battery" value={t.battery_pct === null ? "—" : `${t.battery_pct}%${t.charging ? " ⚡" : ""}`} />
              <Cell label="Firmware" value={t.firmware_version ?? target.capabilities.firmware_version} />
              <Cell label="Last frame" value={ago(t.last_frame_at, now)} />
              <Cell label="Format" value={`${target.effective.pixel_format} · ${target.effective.compression}`} />
              <Cell label="Mode" value={target.effective.mode} />
            </>
          )}
        </dl>
        <div className="-mx-4 -mb-4 grid grid-cols-4 divide-x divide-hairline border-t border-hairline text-xs sm:text-sm [&_a]:inline-flex [&_a]:min-h-11 [&_a]:items-center [&_a]:justify-center [&_a]:hover:bg-panel-800">
          <a href={`/devices/${target.id}`} onClick={onLink} aria-label={`Manage ${target.name}`} className="bg-amber/5 font-medium text-amber">Manage</a>
          <a href={target.kind === "main" ? "/display/matrix" : emulatorPath(target.id)} target="_blank" rel="noreferrer" aria-label={`Preview ${target.name}`} className="text-ink-dim hover:text-ink">Preview ↗</a>
          <a href={`/automation?screen=${target.id}`} aria-label={`Schedule for ${target.name}`} onClick={onLink} className="text-ink-dim hover:text-ink">Schedule</a>
          <a href={`/?screen=${target.id}`} aria-label={`Overview for ${target.name}`} onClick={onLink} className="text-ink-dim hover:text-ink">Overview</a>
        </div>
      </div>
    </li>
  );
}

function Cell({ label, value, tone = "ink" }: { readonly label: string; readonly value: ReactNode; readonly tone?: "ink" | "amber" }) {
  return (
    <div className="flex min-w-0 flex-col gap-1 bg-panel-900 px-3 py-2">
      <dt className="label-engraved">{label}</dt>
      <dd className={`truncate tabular-nums ${tone === "amber" ? "text-amber" : "text-ink-dim"}`}>{value}</dd>
    </div>
  );
}

function PairPanel({
  pending,
  targets,
  onPaired,
  onRejected,
}: {
  readonly pending: readonly PendingDevice[];
  readonly targets: readonly DisplayTarget[];
  readonly onPaired: (target: DisplayTarget) => void;
  readonly onRejected: () => void;
}) {
  const { api } = useApi();
  const now = useNow(1000);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [group, setGroup] = useState("");
  const [replace, setReplace] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const replaceable = targets.filter((t) => t.kind !== "main");

  const approve = (event: SyntheticEvent) => {
    event.preventDefault();
    if (!codeComplete(code) || !name.trim()) return;
    setBusy(true);
    setError(null);
    api.approveDevice(code, name.trim(), group.trim(), replace || null).then(
      (target) => {
        setBusy(false);
        setCode("");
        setName("");
        onPaired(target);
      },
      (e: unknown) => {
        setBusy(false);
        setError(e instanceof Error ? e.message : String(e));
      },
    );
  };

  return (
    <Panel id="pair-display" className="scroll-mt-20" title="Pair a physical display" aside={pending.length > 0 && <span className="font-mono text-[10.5px] uppercase tracking-[0.14em] text-amber">{pending.length} waiting</span>}>
      <form onSubmit={approve} noValidate className="flex flex-col gap-3">
        <Field
          label="Code on the display"
          htmlFor="pair-code"
          hint="Enter the six-character code shown on your display."
        >
          <TextInput
            id="pair-code"
            value={code}
            autoComplete="off"
            autoCapitalize="characters"
            spellCheck={false}
            placeholder="K7Q-M4R"
            className="font-mono text-lg tracking-[0.3em]"
            onChange={(e) => {
              setCode(formatCode(e.target.value));
            }}
          />
        </Field>
        <Field label="Name" htmlFor="pair-name">
          <TextInput id="pair-name" value={name} maxLength={64} placeholder="Hallway e-paper" onChange={(e) => { setName(e.target.value); }} />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Group" htmlFor="pair-group">
            <TextInput id="pair-group" value={group} maxLength={40} placeholder="Optional" onChange={(e) => { setGroup(e.target.value); }} />
          </Field>
          <Field label="Replaces" htmlFor="pair-replace">
            <Select id="pair-replace" value={replace} onChange={(e) => { setReplace(e.target.value); }}>
              <option value="">New display</option>
              {replaceable.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </Select>
          </Field>
        </div>
        {error && <Notice tone="error">{error}</Notice>}
        <div>
          <Button type="submit" variant="primary" busy={busy} disabled={!codeComplete(code) || !name.trim()}>
            Pair display
          </Button>
        </div>
      </form>
      <div className="mt-4 border-t border-hairline pt-3">
        <p className="label-engraved mb-2">Waiting to pair</p>
        {pending.length === 0 ? (
          <p className="text-sm text-ink-faint">No display is waiting. Power one on, or run <code className="font-mono text-ink-dim">pixelhub virtual-device</code>.</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {pending.map((p) => (
              <li key={p.pairing_id} className="flex items-center justify-between gap-2 border border-hairline bg-panel-950 px-3 py-2">
                <div className="min-w-0">
                  <p className="truncate font-mono text-[12px] text-ink" title="Reported by the device, not verified">
                    {p.model}
                  </p>
                  <p className="font-mono text-[10.5px] leading-relaxed text-ink-faint">
                    {technologyLabel(p.technology)} · {p.native_width}×{p.native_height} · from {p.address}
                    <br />
                    Reported by the device · expires in {formatAge(new Date(p.expires_at).getTime() - now)}
                  </p>
                </div>
                <Button
                  size="sm"
                  variant="danger"
                  onClick={() => {
                    api.rejectDevice(p.pairing_id).then(onRejected, onRejected);
                  }}
                >
                  Reject
                </Button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Panel>
  );
}

function focusVirtualSetup() {
  document.getElementById("add-virtual")?.scrollIntoView({ block: "center" });
  document.getElementById("virtual-name")?.focus({ preventScroll: true });
}

function AddVirtualPanel({ onAdded }: { readonly onAdded: (target: DisplayTarget) => void }) {
  const { api } = useApi();
  const profiles = useResource<DisplayProfile[]>(() => api.profiles(), "profiles");
  const [profile, setProfile] = useState(() => sampleProfile(window.location.search, "eink-792x272"));
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const chosen = profiles.resource.data?.find((p) => p.id === profile);

  useEffect(() => {
    if (window.location.hash === "#add-virtual") focusVirtualSetup();
  }, []);

  const add = (event: SyntheticEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    api.addVirtual(profile, name.trim() || null).then(
      (target) => {
        setBusy(false);
        setName("");
        onAdded(target);
      },
      (e: unknown) => {
        setBusy(false);
        setError(e instanceof Error ? e.message : String(e));
      },
    );
  };

  return (
    <Panel title="Add virtual display" id="add-virtual">
      <form onSubmit={add} noValidate className="flex flex-col gap-3">
        <p className="text-sm leading-relaxed text-ink-dim">Preview apps and schedules in your browser without a physical display.</p>
        <Field label="Profile" htmlFor="virtual-profile" hint={chosen?.description}>
          <Select id="virtual-profile" value={profile} onChange={(e) => { setProfile(e.target.value); }}>
            {(profiles.resource.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
          </Select>
        </Field>
        <Field label="Name" htmlFor="virtual-name">
          <TextInput id="virtual-name" value={name} maxLength={64} placeholder={chosen?.label ?? "Virtual display"} onChange={(e) => { setName(e.target.value); }} />
        </Field>
        {profiles.resource.error && <Notice tone="error">{profiles.resource.error.message}</Notice>}
        {error && <Notice tone="error">{error}</Notice>}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" busy={busy} disabled={!chosen}>
            Create virtual display
          </Button>
          <Button type="button" disabled={busy} onClick={() => {
            setName(""); setProfile("eink-792x272"); setError(null);
            window.history.replaceState(null, "", window.location.pathname + window.location.search);
            document.getElementById("add-virtual-trigger")?.focus();
            window.scrollTo({ top: 0 });
          }}>Cancel</Button>
        </div>
      </form>
    </Panel>
  );
}

const DISCOVERY_TEXT: Readonly<Record<Discovery["status"]["state"], string>> = {
  off: "Off: devices need the server's address typed into their setup portal.",
  not_installed: "The optional zeroconf package is not installed.",
  advertising: "Advertising",
  error: "Not advertising",
};

function DiscoveryPanel() {
  const { api } = useApi();
  const discovery = useResource<Discovery>(() => api.discovery(), "discovery");
  const [error, setError] = useState<string | null>(null);
  const data = discovery.resource.data;
  return (
    <Panel
      title="Discovery (mDNS)"
      aside={
        data && (
          <Toggle
            checked={data.mdns}
            label="Advertise PixelHub on the network"
            onChange={(next) => {
              api.putDiscovery(next).then(discovery.set, (e: unknown) => {
                setError(e instanceof Error ? e.message : String(e));
              });
            }}
          />
        )
      }
    >
      {data ? (
        <p className="text-sm leading-relaxed text-ink-dim">
          {DISCOVERY_TEXT[data.status.state]}
          {data.status.service && <span className="block font-mono text-[11px] text-ink-faint">{data.status.service}</span>}
          {data.status.message && <span className="block text-xs text-ink-faint">{data.status.message}</span>}
        </p>
      ) : (
        <Loading />
      )}
      {error && <Notice tone="error" className="mt-2">{error}</Notice>}
    </Panel>
  );
}
